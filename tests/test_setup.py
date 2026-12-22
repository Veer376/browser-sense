"""What a brand-new user meets first: identity, browser choice, setup, pairing. No browser needed."""

import contextlib
import importlib.util
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from support import WINDOWS, Scratch, as_a_person, new_computer

SCRIPT = Path(__file__).resolve().parents[1] / "skills/browser-sense/scripts/pw.py"
SPEC = importlib.util.spec_from_file_location("pw_first_run", SCRIPT)
pw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pw)
setup = pw.setup

TOKEN = "T" * 43


def executable(path: Path, text: str = "#!/bin/sh\nexit 0\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


class EmptyHome(unittest.TestCase):
    """Each test gets an empty home folder and a PATH with nothing of the developer's on it."""

    def setUp(self):
        directory = Scratch()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve() / "home"
        self.home.mkdir()
        self.bin = self.home / ".local/bin"
        environment = mock.patch.dict(os.environ, new_computer(self.home), clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def run_pw(self, *args, **extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, extra), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pw.main(list(args))
        return code, out.getvalue(), err.getvalue()


class IdentityTests(unittest.TestCase):
    def test_claude_code_conversations_get_their_own_session(self):
        first, _, explicit = pw.extract_session(["snapshot"], {"CLAUDE_CODE_SESSION_ID": "one"})
        again, _, _ = pw.extract_session(["snapshot"], {"CLAUDE_CODE_SESSION_ID": "one"})
        other, _, _ = pw.extract_session(["snapshot"], {"CLAUDE_CODE_SESSION_ID": "two"})
        self.assertRegex(first, r"^claude-[0-9a-f]{12}$")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertFalse(explicit)
        self.assertEqual(pw._owner({"CLAUDE_CODE_SESSION_ID": "one"}), "claude:one")

    def test_codex_started_from_claude_code_is_codex(self):
        env = {"CLAUDE_CODE_SESSION_ID": "outer", "CODEX_THREAD_ID": "inner"}
        self.assertEqual(pw.extract_session(["snapshot"], env)[0], "codex-inner")
        self.assertEqual(pw._owner(env), "codex:inner")

    def test_antigravity_conversations_get_their_own_session(self):
        first, _, explicit = pw.extract_session(["snapshot"], {"ANTIGRAVITY_CONVERSATION_ID": "one"})
        again, _, _ = pw.extract_session(["snapshot"], {"ANTIGRAVITY_CONVERSATION_ID": "one"})
        other, _, _ = pw.extract_session(["snapshot"], {"ANTIGRAVITY_CONVERSATION_ID": "two"})
        self.assertRegex(first, r"^agy-[0-9a-f]{12}$")
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertFalse(explicit)

    def test_antigravity_started_from_claude_code_is_antigravity(self):
        env = {"CLAUDE_CODE_SESSION_ID": "outer", "ANTIGRAVITY_CONVERSATION_ID": "inner"}
        self.assertTrue(pw.extract_session(["snapshot"], env)[0].startswith("agy-"))
        self.assertEqual(pw._owner(env), "antigravity:inner")


class BrowserChoiceTests(EmptyHome):
    def test_a_new_user_gets_a_separate_browser(self):
        self.assertEqual(pw.browser_mode({}), "standalone")

    def test_pairing_switches_to_their_own_chrome_and_the_variable_wins(self):
        token_file = pw.chrome_token_file()
        token_file.parent.mkdir(parents=True)
        token_file.write_text(f"PLAYWRIGHT_MCP_EXTENSION_TOKEN={TOKEN}\n", encoding="utf-8")
        self.assertEqual(pw.browser_mode({}), "existing")
        self.assertEqual(pw.browser_mode({"PW_BROWSER_MODE": "standalone"}), "standalone")
        env = pw.prepared_environment({"PW_BROWSER_MODE": "standalone", "PWTEST_SOCKETS_DIR": str(self.home / "s")})
        self.assertNotIn("PLAYWRIGHT_MCP_EXTENSION_TOKEN", env)

    def test_a_profile_folder_that_is_open_elsewhere_is_named_plainly(self):
        folder = self.home / "profile"
        folder.mkdir()
        lock = folder / ("lockfile" if WINDOWS else "SingletonLock")
        lock.write_bytes(b"") if WINDOWS else lock.symlink_to(f"some-mac.local-{os.getpid()}")
        opened = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(pw, "_session_is_open", return_value=False), \
                mock.patch.object(pw, "run_visible", return_value=opened) as run:
            for args in (["open", "--profile", str(folder)], ["open", f"--profile={folder}", "https://example.com"]):
                with self.assertRaisesRegex(pw.PwError, "already open"):
                    pw.managed_open(args, "one", {"PW_BROWSER_MODE": "standalone"})
            run.assert_not_called()
            lock.unlink()
            if not WINDOWS:
                dead = subprocess.Popen([sys.executable, "-c", ""])
                dead.wait()
                lock.symlink_to(f"some-mac.local-{dead.pid}")
            self.assertEqual(pw.managed_open(["open", "--profile", str(folder)], "one", {}), 0)
            run.assert_called_once()


class SandboxTests(EmptyHome):
    def test_each_agent_is_told_how_to_leave_its_sandbox(self):
        for variable, words in (
            ("CODEX_SANDBOX", "request escalated permissions"),
            ("CODEX_SANDBOX_NETWORK_DISABLED", "request escalated permissions"),
            ("SANDBOX_RUNTIME", "turn the sandbox off"),
        ):
            for command in (["setup"], ["doctor"], ["--session=x", "open", "https://example.com"]):
                with self.subTest(variable=variable, command=command), \
                        mock.patch.object(pw, "run_upstream", side_effect=AssertionError("must not start")):
                    code, _, err = self.run_pw(*command, **{variable: "1"})
                    self.assertEqual(code, 2)
                    self.assertIn("inside its sandbox", err)
                    self.assertIn(words, err)
                    self.assertNotIn("unknown_failure", err)

    def test_antigravity_is_told_only_when_macos_says_it_is_in_a_sandbox(self):
        env = {"ANTIGRAVITY_CONVERSATION_ID": "one"}
        for inside in (True, False):
            with self.subTest(inside=inside), mock.patch.object(pw.setup.system, "in_mac_sandbox", return_value=inside):
                problem = pw.setup.sandbox_problem(env)
                self.assertEqual(bool(problem), inside)
        self.assertIsNone(pw.setup.sandbox_problem({}))
        with mock.patch.object(pw.setup.system, "in_mac_sandbox", return_value=True):
            self.assertIn("BypassSandbox", pw.setup.sandbox_problem(env))

    @unittest.skipUnless(sys.platform == "darwin", "asks macOS")
    def test_macos_knows_whether_a_command_is_in_a_sandbox(self):
        ask = [sys.executable, "-c", "import pw_system; print(pw_system.in_mac_sandbox())"]
        env = {**os.environ, "PYTHONPATH": str(Path(pw.__file__).parent), "PYTHONDONTWRITEBYTECODE": "1"}
        inside = subprocess.run(["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)", *ask],
                                env=env, capture_output=True, text=True, check=True)
        self.assertEqual(inside.stdout.strip(), "True")

    def test_help_works_anywhere(self):
        code, out, _ = self.run_pw("--help", CODEX_SANDBOX="seatbelt")
        self.assertEqual(code, 0)
        self.assertIn("pw setup", out)

    def test_own_commands_show_their_help_without_playwright(self):
        for command in ("observe", "replace"):
            for flag in ("--help", "-h"):
                with self.subTest(command=command, flag=flag), \
                        mock.patch.object(pw, "run_visible", side_effect=AssertionError("must not start")), \
                        mock.patch.object(pw, "run_upstream", side_effect=AssertionError("must not start")):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as stop:
                            pw.main([command, flag])
                    self.assertEqual(stop.exception.code, 0)
                    self.assertIn(f"pw {command}", out.getvalue())


class CommandTests(EmptyHome):
    def typed(self, name: str) -> str:
        return f"~/.local/bin/{name}" if WINDOWS else str(self.bin / name)

    def somebody_elses(self, name: str, folder: Path = None) -> Path:
        return executable((folder or self.bin) / (name + (".exe" if WINDOWS else "")), "#!/bin/sh\necho theirs\n")

    def test_a_new_home_gets_the_pw_command_once(self):
        self.assertIsNone(setup.linked_command())
        self.assertEqual(setup.ensure_command(), (self.typed("pw"), "installed"))
        self.assertTrue(setup.is_ours(self.bin / "pw"))
        self.assertEqual(setup.ensure_command()[1], "already there")
        self.assertEqual(setup.linked_command(), self.typed("pw"))
        with mock.patch.object(setup, "ADAPTER", self.home / "browser-sense/scripts/pw.py"):
            self.assertFalse(setup.is_ours(self.bin / "pw"), "it starts another copy of this skill")

    def test_the_short_name_is_used_when_the_folder_is_on_path(self):
        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(setup.ensure_command()[0], "pw")

    def test_someone_elses_pw_is_never_touched(self):
        theirs = self.somebody_elses("pw")
        self.assertEqual(setup.ensure_command(), (self.typed("browser-sense"), "installed"))
        self.assertEqual(theirs.read_text(encoding="utf-8"), "#!/bin/sh\necho theirs\n")

    def test_a_pw_elsewhere_on_path_also_counts_as_taken(self):
        elsewhere = self.home / "tools"
        self.somebody_elses("pw", elsewhere)
        with mock.patch.dict(os.environ, {"PATH": f"{elsewhere}{os.pathsep}{os.environ['PATH']}"}):
            self.assertEqual(setup.ensure_command()[0], self.typed("browser-sense"))
        self.assertFalse((self.bin / "pw").exists())

    def test_both_names_taken_still_leaves_a_command_to_use(self):
        self.somebody_elses("pw")
        self.somebody_elses("browser-sense")
        command, detail = setup.ensure_command()
        self.assertEqual(command, f'python "{setup.ADAPTER.as_posix()}"' if WINDOWS else f"python3 {setup.ADAPTER}")
        self.assertIn("not installed", detail)

    def test_a_newer_version_of_the_plugin_takes_the_command_over_and_another_copy_does_not(self):
        def copy(folder):
            return executable(self.home / folder / "browser-sense/scripts/pw.py")
        old, new = (copy(f".claude/plugins/cache/shop/browser-sense/{v}/skills") for v in ("1.0.0", "1.0.1"))
        for adapter, name, detail in ((old, "pw", "installed"), (new, "pw", "installed"), (new, "pw", "already there"),
                                      (copy(".agents/skills"), "browser-sense", "installed")):
            with self.subTest(adapter=adapter), mock.patch.object(setup, "ADAPTER", adapter):
                self.assertEqual(setup.ensure_command(), (self.typed(name), detail))
                self.assertTrue(setup.is_ours(self.bin / name))

    @unittest.skipUnless(WINDOWS, "a link everywhere else")
    def test_a_command_from_an_older_copy_is_replaced(self):
        with mock.patch.object(setup, "ADAPTER", self.home / "old/browser-sense/scripts/pw.py"):
            setup._install_command(self.bin / "pw")
        self.assertFalse(setup.is_ours(self.bin / "pw"))
        self.assertEqual(setup.ensure_command(), ("~/.local/bin/pw", "installed"))
        self.assertTrue(setup.is_ours(self.bin / "pw"))

    @unittest.skipIf(WINDOWS, "Windows has programs instead of links")
    def test_a_dead_link_from_an_older_copy_is_replaced_and_others_are_not(self):
        self.bin.mkdir(parents=True)
        (self.bin / "pw").symlink_to(self.home / "old/browser-sense/scripts/pw.py")
        self.assertEqual(setup.ensure_command()[1], "installed")
        self.assertEqual((self.bin / "pw").resolve(), setup.ADAPTER)
        (self.bin / "pw").unlink()
        (self.bin / "pw").symlink_to(self.home / "someone/else.py")
        self.assertEqual(setup.ensure_command()[0], str(self.bin / "browser-sense"))
        self.assertTrue((self.bin / "pw").is_symlink())


class PrerequisiteTests(EmptyHome):
    def node(self, version: str) -> dict:
        folder = self.home / "node"
        executable(folder / "node", f"#!/bin/sh\necho {version}\n")
        executable(folder / "npm")
        return {"PATH": f"{folder}:/usr/bin:/bin"}

    @unittest.skipIf(WINDOWS, "its stand-ins are shell scripts")
    def test_node_must_be_there_and_new_enough(self):
        self.assertEqual(setup.check_node(self.node("v22.3.0")), "v22.3.0")
        with self.assertRaisesRegex(setup.SetupProblem, "too old .*v18"):
            setup.check_node(self.node("v18.20.8"))
        with self.assertRaisesRegex(setup.SetupProblem, "Node.js is missing"):
            setup.check_node({"PATH": str(self.home)})

    def test_chrome_must_be_there(self):
        with self.assertRaisesRegex(setup.SetupProblem, "google.com/chrome"):
            setup.check_chrome({})
        self.assertEqual(setup.check_chrome({"PLAYWRIGHT_MCP_EXECUTABLE_PATH": sys.executable}), "found")

    def test_missing_prerequisites_are_all_reported_before_anything_is_downloaded(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), \
                mock.patch.object(setup, "fetch_cli", side_effect=AssertionError("must not download")):
            code = setup.setup(
                ["--json"], {}, lambda env: {"PATH": str(self.home), "PW_BROWSER_MODE": "standalone"},
                lambda env: ["playwright-cli"],
            )
        report = json.loads(out.getvalue())
        self.assertEqual((code, report["status"]), (1, "needs_you"))
        self.assertEqual([step["name"] for step in report["steps"]], ["Node.js", "Google Chrome"])
        self.assertEqual({step["status"] for step in report["steps"]}, {"problem"})
        self.assertFalse(self.bin.exists())


class ReportTests(EmptyHome):
    def test_only_a_slow_step_says_what_it_is_doing(self):
        for seconds, as_json, expected in ((0.2, False, True), (0, False, False), (0.2, True, False)):
            out = io.StringIO()
            real = setup.threading.Timer
            with self.subTest(seconds=seconds, as_json=as_json), contextlib.redirect_stdout(out), \
                    mock.patch.object(setup.threading, "Timer", side_effect=lambda _, say: real(0.05, say)):
                with setup.Report(as_json).patience("downloading"):
                    time.sleep(seconds)
            self.assertEqual("downloading..." in out.getvalue(), expected)

    def test_it_ends_with_what_to_do_next_with_the_person(self):
        def last_lines(mode):
            out = io.StringIO()
            test = mock.Mock(hands=mock.Mock(return_value="h"), ears=mock.Mock(return_value="e"),
                             eyes=mock.Mock(return_value="y"))
            with contextlib.redirect_stdout(out), mock.patch.multiple(
                    setup, check_node=mock.Mock(return_value="v22"), check_chrome=mock.Mock(return_value="found"),
                    fetch_cli=mock.Mock(return_value="0.1.19"), ensure_pillow=mock.Mock(return_value="ready"),
                    fetch_video_encoder=mock.Mock(return_value="ready"), SelfTest=mock.Mock(return_value=test)):
                self.assertEqual(setup.setup([], {}, lambda _: {"PW_BROWSER_MODE": mode}, lambda _: ["x"]), 0)
            return out.getvalue().split("Next, together with the person")[1]
        command = "~/.local/bin/pw" if WINDOWS else str(self.bin / "pw")
        fresh = last_lines("standalone")
        self.assertRegex(fresh, rf"1\. Connect their Chrome: +{command} pair --install\n")
        self.assertRegex(fresh, rf"2\. Say hello: +{command} open --headed {re.escape(setup.HELLO_URL)}\n")
        self.assertRegex(fresh, rf"3\. Finish: +{command} close\n")
        self.assertNotIn("Connect", last_lines("existing"), "their Chrome is already paired")


class PrivatePythonTests(EmptyHome):
    def test_observe_moves_to_the_private_python_only_when_needed(self):
        python = executable(setup.private_python())
        with mock.patch.object(setup.os, "execve") as execve, mock.patch.object(setup.system, "WINDOWS", False), \
                mock.patch.object(setup, "private_python", return_value=python):
            with mock.patch.object(setup, "has_pillow", return_value=True):
                setup.use_private_python(["observe"])
            with mock.patch.object(setup, "has_pillow", return_value=False), \
                    mock.patch.dict(os.environ, {"PW_PRIVATE_PYTHON": "1"}):
                setup.use_private_python(["observe"])
            execve.assert_not_called()
            with mock.patch.object(setup, "has_pillow", return_value=False):
                setup.use_private_python(["observe", "--fps", "2"])
        path, argv, env = execve.call_args.args
        self.assertEqual(path, str(python))
        self.assertEqual(argv, [str(python), str(setup.ADAPTER), "observe", "--fps", "2"])
        self.assertEqual(env["PW_PRIVATE_PYTHON"], "1")

    def test_windows_waits_for_it_and_passes_the_exit_code_on(self):
        python = executable(setup.private_python())
        with mock.patch.object(setup, "has_pillow", return_value=False), mock.patch.object(setup.system, "WINDOWS", True), \
                mock.patch.object(setup, "private_python", return_value=python), \
                mock.patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 7)), \
                self.assertRaises(SystemExit) as ended:
            setup.use_private_python(["observe"])
        self.assertEqual(ended.exception.code, 7)


class PairingTests(EmptyHome):
    def pair(self, text: str):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "pair", "--stdin"], input=text, text=True, capture_output=True,
            env=as_a_person(dict(os.environ)), check=False,
        )

    def test_pairing_saves_the_token_privately_and_never_prints_it(self):
        result = self.pair(TOKEN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        token_file = pw.chrome_token_file()
        if not WINDOWS:
            self.assertEqual(stat.S_IMODE(token_file.stat().st_mode), 0o600)
        self.assertEqual(pw._read_token(token_file), TOKEN)
        code, out, _ = self.run_pw("unpair")
        self.assertEqual(code, 0)
        self.assertIn("deleted", out)
        self.assertFalse(token_file.exists())
        self.assertIn("Nothing to forget", self.run_pw("unpair")[1])

    def test_anything_else_on_the_clipboard_is_refused_without_repeating_it(self):
        result = self.pair("my private shopping list")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("shopping", result.stdout + result.stderr)
        self.assertFalse(pw.chrome_token_file().exists())


class InstallExtensionTests(EmptyHome):
    """`pw pair --install`: the person clicks and copies, and the command notices it by itself."""

    def pair(self, changes, tokens, *args):
        """`changes` is how the clipboard's counter moves; `tokens` says which copies hold a token."""
        counts, copies, opened, out = iter(changes), iter(tokens), [], io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.multiple(
                setup.system, clipboard_change=mock.Mock(side_effect=lambda seen, seconds: next(counts)),
                clipboard=mock.Mock(side_effect=lambda: TOKEN if next(copies) else "something private"),
                open_in_chrome=mock.Mock(side_effect=lambda url: opened.append(url) or True)):
            code = setup.pair(["--install", *args], pw.chrome_token_file())
        self.assertRaises(StopIteration, next, copies)
        return code, out.getvalue(), opened

    def test_it_waits_through_other_copies_until_the_token_comes(self):
        code, out, opened = self.pair(["7", "8", "9"], [False, False, True])
        self.assertEqual(code, 0)
        self.assertEqual(opened, [setup.EXTENSION_URL])
        self.assertEqual(pw._read_token(pw.chrome_token_file()), TOKEN)
        self.assertNotIn("something private", out)
        self.assertLess(out.index("Add to Chrome"), out.index("Copy the token"))
        self.assertIn("From now on `pw open` uses your own Chrome", out)

    def test_a_token_that_is_already_copied_is_enough(self):
        code, out, opened = self.pair(["7"], [True])
        self.assertEqual((code, opened), (0, []))
        self.assertNotIn("Add to Chrome", out)

    def test_no_copy_in_time_is_an_answer_and_can_be_continued(self):
        code, out, _ = self.pair(["7", "7"], [False], "--timeout", "1s")
        self.assertEqual(code, 124)
        self.assertIn("again", out)
        self.assertNotIn("uses your own Chrome", out)
        with mock.patch.object(pw, "_main", return_value=124), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(pw.main(["pair", "--install"]), 124)
        self.assertEqual(err.getvalue(), "", "a wait that runs out is not a failure to diagnose")


class VideoTests(EmptyHome):
    def stop(self, stdout: str):
        result = subprocess.CompletedProcess([], 0, stdout, "")
        out = io.StringIO()
        with mock.patch.object(pw, "run_upstream", return_value=result), contextlib.redirect_stdout(out):
            code = pw.stop_video(["video-stop"], "one", {})
        return code, out.getvalue()

    def test_stop_prints_the_real_path(self):
        video = self.home / "demo.webm"
        video.write_bytes(b"video")
        self.assertEqual(self.stop(f"### Result\n- [Video]({video})\n"), (0, f"Video: {video}\n"))

    def test_stop_preserves_parentheses_and_separates_recordings(self):
        folder = self.home / "Program Files (x86)"
        folder.mkdir()
        first = folder / "Demo (1).webm"
        second = self.home / "Take (edit (2)).webm"
        for video in (first, second):
            video.write_bytes(b"video")
        for separator in ("\n- ", " "):
            with self.subTest(separator=separator):
                output = f"- [Video]({first}){separator}[Video]({second})\n"
                self.assertEqual(self.stop(output), (0, f"Video: {first}\nVideo: {second}\n"))

    def test_a_link_to_a_file_that_was_never_written_is_an_error(self):
        with self.assertRaisesRegex(pw.PwError, "Nothing was recorded.*pw setup"):
            self.stop(f"- [Video]({self.home / 'absent.webm'})\n")

    def test_other_commands_are_left_alone(self):
        self.assertIsNone(pw.stop_video(["video-start"], "one", {}))


if __name__ == "__main__":
    unittest.main()
