"""The parts that differ between macOS, Windows and Linux. They run on whichever this is."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from support import SCRIPTS, WINDOWS, Scratch, as_a_person, new_computer, pw, system

setup = pw.setup
WAIT = "import sys; sys.stdin.read()"


class SystemTests(unittest.TestCase):
    def setUp(self):
        scratch = Scratch()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def python(self, code: str, *args: str) -> subprocess.Popen:
        process = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r})\n{code}", *args],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.addCleanup(process.stdin.close)
        return process

    def test_a_lock_keeps_another_process_out_until_it_ends(self):
        lock = self.root / "one.lock"
        hold = ("import pathlib, pw_system\nwith pw_system.locked(pathlib.Path(sys.argv[1]), sys.argv[2] == 'shared'):\n"
                "    print('in', flush=True); sys.stdin.read()")
        for mine, theirs, waits in (("shared", "shared", False), ("shared", "alone", True), ("alone", "alone", True)):
            with self.subTest(mine=mine, theirs=theirs):
                first = self.python(hold, str(lock), mine)
                self.assertEqual(first.stdout.readline(), "in\n")
                second = self.python(hold, str(lock), theirs)
                heard = []
                reader = threading.Thread(target=lambda: heard.append(second.stdout.readline()))
                reader.start()
                reader.join(0.7 if waits else 10)
                self.assertEqual(heard, [] if waits else ["in\n"])
                first.kill()  # not even a chance to clean up
                reader.join(10)
                self.assertEqual(heard, ["in\n"])
                second.kill()

    def test_it_knows_which_processes_run(self):
        process = self.python(WAIT)
        self.assertTrue(system.running(process.pid))
        self.assertTrue(system.running(os.getpid()))
        process.kill()
        process.wait()
        self.assertFalse(system.running(process.pid))

    def test_it_finds_what_a_process_started_except_a_browser(self):
        browser = self.root / ("chrome.exe" if WINDOWS else "chrome")
        shutil.copy(shutil.which("where" if WINDOWS else "sleep"), browser)
        parent = self.python(
            "import subprocess\n"
            f"one = subprocess.Popen([sys.executable, '-c', {WAIT!r}], stdin=subprocess.PIPE)\n"
            "print(one.pid, flush=True); sys.stdin.read(); one.kill()")
        child = int(parent.stdout.readline())
        self.assertIn(child, system.descendants(parent.pid))
        table = "\n".join(f"{pid} {ppid}{' 5' if WINDOWS else ''} {name}" for pid, ppid, name in (
            (10, 1, "node"), (11, 10, "node"), (12, 11, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            (13, 12, "helper"), (14, 11, "chrome.exe"), (15, 11, "npm")))
        with mock.patch.object(system.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, table)):
            self.assertEqual(sorted(system.descendants(10)), [11, 15])

    def test_a_private_file_is_whole_and_leaves_nothing_else(self):
        path = self.root / "note.json"
        system.write_private(path, "first")
        with path.open() as reader:  # somebody reads it at this moment
            threading.Timer(0.2, reader.close).start()
            system.write_private(path, "second 👋")
        self.assertEqual(path.read_text(encoding="utf-8"), "second 👋")
        self.assertEqual([item.name for item in self.root.iterdir()], ["note.json"])
        if not WINDOWS:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_chrome_is_found_where_it_usually_is(self):
        found = system.chrome(dict(os.environ))
        self.assertTrue(found is None or Path(found).is_file())
        if WINDOWS:
            program = self.root / "Google/Chrome/Application/chrome.exe"
            program.parent.mkdir(parents=True)
            program.write_bytes(b"")
            self.assertEqual(system.chrome({"LOCALAPPDATA": str(self.root)}), str(program))
            self.assertIsNone(system.chrome({"LOCALAPPDATA": str(self.root / "empty")}))

    @mock.patch.multiple(system, MAC=False, WINDOWS=False)
    @mock.patch.object(shutil, "which", return_value="/fake/reader")
    @mock.patch.object(subprocess, "run")
    def test_linux_clipboard_stops_at_first_success_even_if_empty(self, run, which):
        for output in ("example", ""):
            with self.subTest(output=output):
                run.reset_mock()
                run.side_effect = [subprocess.CompletedProcess([], 1, "partial"),
                                   subprocess.CompletedProcess([], 0, output)]
                self.assertEqual(system.clipboard(), output)
                self.assertEqual([call.args[0][0] for call in run.call_args_list], ["wl-paste", "xclip"])

    @mock.patch.multiple(system, MAC=False, WINDOWS=False)
    @mock.patch.object(shutil, "which", return_value="/fake/reader")
    @mock.patch.object(subprocess, "run")
    def test_a_clipboard_without_text_is_empty_and_not_broken(self, run, which):
        for said in ("Nothing is copied", 'Clipboard content is not available as inferred output type "text"',
                     "xclip: Error: There is no owner for the CLIPBOARD selection", "Error: target STRING not available"):
            with self.subTest(said=said):
                run.reset_mock()
                run.return_value = subprocess.CompletedProcess([], 1, "", said)
                self.assertEqual(system.clipboard(), "")
                run.assert_called_once()

    @mock.patch.multiple(system, MAC=False, WINDOWS=False)
    @mock.patch.object(shutil, "which", return_value="/fake/reader")
    @mock.patch.object(subprocess, "run")
    def test_failed_readers_do_not_expose_clipboard_data(self, run, which):
        run.side_effect = [OSError("private"), subprocess.CompletedProcess([], 1, "private"),
                           subprocess.CompletedProcess([], 1, "", "private")]
        with self.assertRaisesRegex(OSError, "failed") as caught:
            system.clipboard()
        self.assertNotIn("private", str(caught.exception))
        self.assertEqual([call.args[0][0] for call in run.call_args_list], ["wl-paste", "xclip", "xsel"])

    def test_a_copy_is_noticed_without_looking_at_it(self):
        if system.MAC:
            # On a clipboard of its own, so the one of whoever runs the tests is neither read nor changed.
            board = f"$.NSPasteboard.pasteboardWithName('browser-sense-test-{os.getpid()}')"
            script = system.CLIPBOARD_JS.replace("$.NSPasteboard.generalPasteboard", board)
            self.assertNotEqual(script, system.CLIPBOARD_JS)
            copy = ["/usr/bin/osascript", "-l", "JavaScript", "-e",
                    f"ObjC.import('AppKit'); {board}.clearContents; {board}.setStringForType($('x'), 'public.utf8-plain-text')"]
            patch = mock.patch.object(system, "CLIPBOARD_JS", script)
        elif WINDOWS and os.environ.get("CI"):
            copy = [*system.POWERSHELL, "Set-Clipboard 'copied'"]
            patch = mock.patch.object(system, "MAC", False)
        else:
            self.skipTest("would change the clipboard of whoever runs this")
        with patch:
            before = system.clipboard_change("", 0)
            self.assertEqual(system.clipboard_change(before, 0.2), before)
            subprocess.run(copy, check=True, capture_output=True)
            self.assertNotEqual(system.clipboard_change(before, 5), before)
        if WINDOWS:
            self.assertEqual(system.clipboard().strip(), "copied")


@unittest.skipUnless(WINDOWS, "the command is a link everywhere else")
class WindowsCommandTests(unittest.TestCase):
    """What a person or an agent types has to arrive as it was, from every shell of Windows."""

    WORDS = ["https://example.com/?a=1&b=2", "/help", "/", "50% & more", "h\u00e9 \U0001f44b", "a\\b", "^caret", "it's"]

    def setUp(self):
        scratch = Scratch("bs with space ")
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        fake = self.home / "fake_cli.py"
        fake.write_text("import json, sys\nprint('{\"browsers\": []}' if 'list' in sys.argv else 'HEARD ' + json.dumps(sys.argv[2:]))\n")
        self.env = as_a_person({**os.environ, **new_computer(self.home), "PATH": os.environ["PATH"], "PW_BROWSER_MODE": "standalone",
                                "PW_OUTPUT_DIR": str(self.home / "out"), "PW_PLAYWRIGHT_CLI": shlex.join([sys.executable, str(fake)])})
        with mock.patch.dict(os.environ, self.env):
            self.assertEqual(setup.ensure_command(), ("~/.local/bin/pw", "installed"))
            self.assertEqual(setup.ensure_command(), ("~/.local/bin/pw", "already there"))
            with mock.patch.object(setup.sys, "executable", "C:\\another\\python.exe"):
                self.assertEqual(setup.ensure_command()[1], "installed", "its Python may be gone")
            self.assertEqual(setup.ensure_command()[1], "installed")

    def heard(self, *command: str) -> list[str]:
        result = subprocess.run(command, env=self.env, cwd=self.home, encoding="utf-8", capture_output=True, check=False)
        lines = [line for line in result.stdout.splitlines() if line.startswith("HEARD ")]
        self.assertTrue(lines, f"{command[0]}: {result.returncode} {result.stdout[-500:]} {result.stderr[-1500:]}")
        return json.loads(lines[0][6:])

    def test_the_program_itself(self):
        words = [*self.WORDS, 'say "hi"']
        self.assertEqual(self.heard(str(self.home / ".local/bin/pw.exe"), "-s=x", "upstream", "eval", *words), ["eval", *words])

    def test_powershell(self):
        quoted = " ".join("'" + word.replace("'", "''") + "'" for word in self.WORDS)
        for shell in filter(shutil.which, ("powershell", "pwsh")):
            with self.subTest(shell=shell):
                self.assertEqual(self.heard(shell, "-NoProfile", "-Command", f"~/.local/bin/pw -s=x upstream eval {quoted}"),
                                 ["eval", *self.WORDS])

    def test_git_bash(self):
        bash = Path(os.environ.get("PROGRAMFILES", "C:\\Program Files")) / "Git/bin/bash.exe"
        if not bash.is_file():
            self.skipTest("Git is not installed")
        typed = " ".join(map(shlex.quote, self.WORDS))
        self.assertEqual(self.heard(str(bash), "-c", f"~/.local/bin/pw -s=x upstream eval {typed}"), ["eval", *self.WORDS])
        places = self.heard(str(bash), "-c", "~/.local/bin/pw -s=x upstream eval /tmp/a.png --filename=/c/Users/a.js --to=/nowhere/b")
        self.assertRegex(places[1], r"(?i)^[A-Z]:/.*/a\.png$")
        self.assertEqual([place.lower() for place in places[2:]], ["--filename=c:/users/a.js", "--to=/nowhere/b"])
        self.assertEqual(self.heard(str(bash), "-c", f'"{Path(sys.executable).as_posix()}" "{pw.__file__}" -s=x upstream eval /help'),
                         ["eval", "/help"], "without the command, as in the first line of the setup")

    def test_the_exit_code_comes_through(self):
        result = subprocess.run([str(self.home / ".local/bin/pw.exe"), "tab-select", "1"], env=self.env, capture_output=True)
        self.assertEqual(result.returncode, 2, result.stderr)


if __name__ == "__main__":
    unittest.main()
