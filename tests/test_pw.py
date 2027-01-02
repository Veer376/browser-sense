from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import WINDOWS, home, new_computer

SCRIPT = Path(__file__).parents[1] / "skills/browser-sense/scripts/pw.py"
SPEC = importlib.util.spec_from_file_location("pw_adapter", SCRIPT)
assert SPEC and SPEC.loader
pw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pw)


class SessionTests(unittest.TestCase):
    def test_thread_session_is_default(self):
        session, args, explicit = pw.extract_session(
            ["snapshot"], {"CODEX_THREAD_ID": "abc-123"}
        )
        self.assertEqual(session, "codex-abc-123")
        self.assertEqual(args, ["snapshot"])
        self.assertFalse(explicit)

    def test_all_session_spellings_are_normalized(self):
        for args in (["-s=one", "snapshot"], ["--session", "one", "snapshot"]):
            with self.subTest(args=args):
                session, cleaned, explicit = pw.extract_session(list(args), {})
                self.assertEqual(session, "one")
                self.assertEqual(cleaned, ["snapshot"])
                self.assertTrue(explicit)

    def test_conflicting_sessions_fail(self):
        with self.assertRaises(pw.PwError):
            pw.extract_session(["-s=one", "--session=two", "snapshot"], {})

    def test_names_that_mean_something_else_to_us_are_refused(self):
        for name in (".", "..", "...", "global", "Global"):
            for args, env in (([f"--session={name}", "close"], {}), (["close"], {"PLAYWRIGHT_CLI_SESSION": name})):
                with self.subTest(name=name, env=env), self.assertRaisesRegex(pw.PwError, "cannot be a session name"):
                    pw.extract_session(args, env)
        for name in ("a..b", ".hidden", "global-news"):
            self.assertEqual(pw.extract_session([f"-s={name}", "close"], {})[0], name)


class HelpWithoutSessionTests(unittest.TestCase):
    def test_custom_help_needs_no_session_or_browser(self):
        with tempfile.TemporaryDirectory() as directory:
            env = new_computer(Path(directory))
            for args in (["listen", "--help"], ["listen", "next", "--help"],
                         ["notes", "--help"], ["say", "--help"], ["say", "-h"], ["say", "-draft", "--help"],
                         ["point", "--help"], ["ask", "--help"],
                         ["--json", "listen", "next", "-h"]):
                with self.subTest(args=args):
                    result = subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                                            text=True, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout)
                    self.assertNotIn("Traceback", result.stderr)

    def test_say_treats_help_after_separator_as_message_text(self):
        with mock.patch.dict(os.environ, {"PLAYWRIGHT_CLI_SESSION": "test"}, clear=True), \
                mock.patch.object(pw, "prepared_environment", return_value={}), \
                mock.patch.object(pw, "_refuse_sandbox"), \
                mock.patch.object(pw, "command_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(pw, "_mail", return_value=object()), \
                mock.patch.object(pw.notes, "say", return_value=0) as say:
            self.assertEqual(pw._main(["say", "--", "--help"]), 0)
            self.assertEqual(say.call_args.args[0], ["--", "--help"])

    def test_actual_custom_commands_still_require_a_session(self):
        with tempfile.TemporaryDirectory() as directory:
            env = new_computer(Path(directory))
            for args in (["listen", "list"], ["notes"], ["say", "hello"], ["ask", "Seat?"], ["point", "--clear"]):
                with self.subTest(args=args):
                    result = subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                                            text=True, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("No browser session identity", result.stderr)


class PrivateState(unittest.TestCase):
    """The adapter's own state goes to a temporary folder, never to the home of whoever runs the tests."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        patch = mock.patch.object(pw, "_lock_root", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)


class OpenTests(PrivateState):
    """`pw open` means: this page, in a browser like I describe."""

    def open(self, *args, running=True, mode="standalone", listening=()):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(pw, "_session_is_open", return_value=running), \
                mock.patch.object(pw, "run_visible", return_value=done) as visible, \
                mock.patch.object(pw, "run_upstream", return_value=done) as attach, \
                mock.patch.object(pw, "_save_sign_in"), \
                mock.patch.object(pw.listen, "live_listeners", return_value=list(listening)), \
                contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()):
            code = pw.managed_open(["open", *args], "one", {"PW_BROWSER_MODE": mode})
        self.said = errors.getvalue()
        self.attached = attach.called
        return code if code is None else (visible.call_args.args[0] if visible.called else [])

    def test_a_phone_sized_screen_lasts_for_one_open(self):
        self.assertEqual(self.open("u", "--mobile", running=False), ["open", "u", "--mobile"])
        self.assertEqual(self.said, "")
        self.assertEqual(self.open("u2", "--mobile"), ["goto", "u2"])
        self.assertEqual(self.open("u3"), ["open", "u3"])
        self.assertIn("new browser window", self.said)
        self.assertEqual(self.open("u4"), ["goto", "u4"])
        self.assertEqual(self.open("u5", "--device", "iPhone 15"), ["open", "u5", "--device=iPhone 15"])

    def test_a_visible_window_and_a_profile_last_until_the_browser_closes(self):
        folder = str(self.root / "profile")
        self.open("u", "--profile", folder, running=False)
        self.assertEqual(self.open("u", "--headed"), ["open", "u", f"--profile={folder}", "--headed"])
        self.assertEqual(self.open("u2"), ["goto", "u2"])
        self.assertEqual(self.open("u3", "--profile", folder), ["goto", "u3"])
        self.assertEqual(self.open("u4", running=False), ["open", "u4"], "a closed browser is forgotten")

    def test_the_persons_own_chrome_comes_back_after_a_phone_sized_screen(self):
        self.assertEqual(self.open("u", running=False, mode="existing"), ["goto", "u"])
        self.assertTrue(self.attached)
        self.assertEqual(self.open("u", mode="existing"), ["goto", "u"])
        self.assertFalse(self.attached)
        self.assertEqual(self.open("u", "--headed", mode="existing"), ["goto", "u"])
        self.assertTrue(self.attached, "the page behind theirs has to come to the front")
        self.assertEqual(self.open("u", mode="existing"), ["goto", "u"])
        self.assertFalse(self.attached, "and then it stays there")
        self.assertEqual(self.open("u", "--mobile", mode="existing"), ["open", "u", "--mobile"])
        self.assertEqual(self.open("u", mode="existing"), ["goto", "u"])
        self.assertTrue(self.attached)

    def test_a_task_without_their_accounts_stays_out_of_their_chrome(self):
        self.assertEqual(self.open("u", "--separate", running=False, mode="existing"), ["open", "u"])
        self.assertFalse(self.attached)
        self.assertEqual(self.open("u2", mode="existing"), ["goto", "u2"], "until the browser closes")
        self.assertEqual(self.open("u3", "--mobile", mode="existing"), ["open", "u3", "--mobile"])
        self.assertEqual(self.open("u4", mode="existing"), ["open", "u4"])
        self.assertFalse(self.attached)
        self.assertEqual(self.open("u5", running=False, mode="existing"), ["goto", "u5"])
        self.assertTrue(self.attached, "a new browser is theirs again")
        self.assertEqual(self.open("u6", "--separate", mode="existing"), ["open", "u6"])
        # Without their Chrome there is only the separate one, so nothing changes.
        self.open("u", running=False)
        self.assertEqual(self.open("u2", "--separate"), ["goto", "u2"])

    def test_json_after_the_address_changes_only_what_is_printed(self):
        for option in ("--json", "--raw"):
            with self.subTest(option=option):
                self.assertEqual(self.open("u", option, running=False, mode="existing"), [option, "goto", "u"])
                self.assertTrue(self.attached, "their own Chrome")
                self.assertEqual(self.open("u2", option, mode="existing"), [option, "goto", "u2"])
                self.assertFalse(self.attached, "it is open already")
                self.assertEqual(self.open(option, "u3", "--mobile", running=False), [option, "open", "u3", "--mobile"])

    def test_an_unknown_device_is_refused_before_an_open_browser_changes(self):
        devices = ["iPhone 15", "iPhone 15 Pro", "Pixel 7"]
        done = subprocess.CompletedProcess([], 0, "", "")
        for name, close in (("iphone 15", "iPhone 15"), ("iPhone 14", "iPhone 15")):
            with self.subTest(name=name), \
                    mock.patch.object(pw, "_known_devices", return_value=devices), \
                    mock.patch.object(pw, "_session_is_open", return_value=True) as is_open, \
                    mock.patch.object(pw, "run_visible", return_value=done) as visible, \
                    mock.patch.object(pw, "run_upstream", return_value=done) as attach, \
                    mock.patch.object(pw, "_save_sign_in"), \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(pw.PwError) as caught:
                    pw.managed_open(["open", "u", "--device", name], "one", {"PW_BROWSER_MODE": "standalone"})
            message = str(caught.exception)
            self.assertIn(f"Unknown device {name!r}", message)
            self.assertIn(close, message)
            is_open.assert_not_called()
            visible.assert_not_called()
            attach.assert_not_called()

    def test_a_device_list_that_cannot_be_read_leaves_open_as_before(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(pw, "_known_devices", return_value=None), \
                mock.patch.object(pw, "_session_is_open", return_value=False), \
                mock.patch.object(pw, "run_visible", return_value=done) as visible:
            code = pw.managed_open(["open", "u", "--device", "Some Phone"], "one", {"PW_BROWSER_MODE": "standalone"})
        self.assertEqual(code, 0)
        self.assertEqual(visible.call_args.args[0], ["open", "u", "--device=Some Phone"])

    def test_device_names_are_read_from_playwright_next_to_the_cli(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cli = root / "node_modules/@playwright/cli/playwright-cli.js"
            core = root / "node_modules/playwright-core"
            cli.parent.mkdir(parents=True)
            core.mkdir(parents=True)
            cli.write_text("", encoding="utf-8")
            (core / "index.js").write_text(
                "module.exports = { devices: { 'iPhone 15': {}, 'Pixel 7': {} } };", encoding="utf-8")
            node = shutil.which("node")
            if not node:
                self.skipTest("Node.js is not installed")
            env = {**os.environ, "PW_PLAYWRIGHT_CLI": shlex.join([Path(node).as_posix(), cli.as_posix()])}
            self.assertEqual(sorted(pw._known_devices(env)), ["Pixel 7", "iPhone 15"])
            (core / "index.js").unlink()
            self.assertIsNone(pw._known_devices(env))
            for command in (node, "no-such-program"):  # a single word has no folders above it to look in
                self.assertIsNone(pw._known_devices({**env, "PW_PLAYWRIGHT_CLI": shlex.quote(Path(command).as_posix())}))

    def test_options_this_adapter_does_not_know_are_left_to_playwright(self):
        for args in (("u", "--new-option"), ("u", "--headed=false"), ("u", "--device")):
            with self.subTest(args=args):
                self.assertIsNone(self.open(*args))

    def test_a_page_someone_listens_to_is_not_replaced(self):
        self.open("chat", running=False)
        for args in (("site",), ("site", "--mobile")):
            with self.subTest(args=args), self.assertRaisesRegex(pw.PwError, "listening to this page .inbox."):
                self.open(*args, listening=["inbox"])
        self.assertEqual(self.open(listening=["inbox"]), [], "asking whether the browser is ready harms nothing")

    def test_closing_forgets_the_session(self):
        env = {"PW_BROWSER_MODE": "standalone", "CLAUDE_CODE_SESSION_ID": "first"}
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                mock.patch.object(pw, "_session_is_open", return_value=False), \
                mock.patch.object(pw, "run_visible", return_value=done):
            pw.main(["--session=work", "open", "u", "--mobile"])
            pw.listen.save_registry(self.root, "work", {"inbox": {"state": "active"}})
            self.assertTrue((self.root / "work.owner.json").exists())
            self.assertEqual(pw.main(["--session=work", "close"]), 0)
            self.assertEqual(pw.listen.load_registry(self.root, "work"), {})
            self.assertFalse(list(self.root.glob("work.*.json")))
            os.environ["CLAUDE_CODE_SESSION_ID"] = "second"
            self.assertEqual(pw.main(["--session=work", "open", "u"]), 0, "the name is free again")


    def test_a_sign_in_is_written_down_only_for_a_browser_with_its_own_folder(self):
        for options, saved in (({"--profile": "p"}, True), ({"--persistent": None}, True), ({"--headed": None}, False), (None, False)):
            with self.subTest(options=options), \
                    mock.patch.object(pw, "_opened_with", return_value=None if options is None else {"options": options}), \
                    mock.patch.object(pw, "_run_generated_code", return_value=subprocess.CompletedProcess([], 1)) as run:
                pw._save_sign_in("work", {})
                self.assertEqual(run.called, saved)

    def test_asking_for_our_browsers_does_not_watch_everybody_elses(self):
        for args, own in ((["list", "--json"], True), (["list", "--all"], False), (["snapshot"], False)):
            with self.subTest(args=args), mock.patch.object(pw.subprocess, "run") as run:
                pw.run_upstream(args, "work", {"PW_PLAYWRIGHT_CLI": shlex.quote(sys.executable)}, capture=True)
                self.assertEqual("PWTEST_SERVER_REGISTRY" in run.call_args.kwargs["env"], own)

    def test_closing_waits_until_chrome_has_written_the_sign_in_down(self):
        place = self.root / "profile/Default" / ("Network" if pw.system.WINDOWS else "")
        place.mkdir(parents=True)
        cookies, journal = place / "Cookies", place / "Cookies-journal"
        cookies.write_text("old")
        journal.write_text("")
        os.utime(cookies, (1, 1))
        steps = [lambda: journal.write_text("writing"), lambda: cookies.write_text("new"), lambda: journal.write_text("")]
        done = subprocess.CompletedProcess([], 0)
        with mock.patch.object(pw, "_opened_with", return_value={"options": {"--profile": str(self.root / "profile")}}), \
                mock.patch.object(pw, "_run_generated_code", return_value=done), \
                mock.patch.object(pw.time, "sleep", side_effect=lambda _: steps.pop(0)()):
            pw._save_sign_in("work", {})
        self.assertEqual(steps, [], "it went on before Chrome was done")

    def test_a_sign_in_is_written_down_before_the_browser_closes_or_is_replaced(self):
        env = {"PW_BROWSER_MODE": "standalone", "CLAUDE_CODE_SESSION_ID": "first"}
        folder = str(self.root / "profile")
        for again, saved in ((("close",), True), (("open", "u", "--headed"), True), (("open", "u2"), False)):
            order = []
            done = subprocess.CompletedProcess([], 0, "", "")
            with self.subTest(again=again), mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                    mock.patch.object(pw.listen, "live_listeners", return_value=[]), \
                    mock.patch.object(pw, "_session_is_open", side_effect=lambda *a, **k: bool(pw._opened_with("work"))), \
                    mock.patch.object(pw, "_save_sign_in", side_effect=lambda *a: order.append("saved")), \
                    mock.patch.object(pw, "run_visible", side_effect=lambda args, *a: order.append(args[0]) or done), \
                    contextlib.redirect_stderr(io.StringIO()):
                pw.main(["--session=work", "open", "u", "--profile", folder])
                order.clear()
                self.assertEqual(pw.main(["--session=work", *again]), 0)
                pw._forget_session("work")
            self.assertEqual(order[0] == "saved", saved, order)


class RefusedFileTests(PrivateState):
    """Chrome keeps files from the extension until the person allows it, and only they can do that."""

    REFUSED = ('### Error\nError: fileChooser.setFiles: Protocol error (DOM.setFileInputFiles): '
               '{"code":-32000,"message":"Not allowed"}\n')

    def main(self, *args, code=1, output=REFUSED):
        done = subprocess.CompletedProcess([], code, output, "")
        with mock.patch.object(pw, "run_visible", return_value=done), \
                mock.patch.object(pw, "_run_generated_code", return_value=done) as code_in_the_page, \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(pw.main(["--session=work", *args]), code)
        return errors.getvalue(), code_in_the_page

    def test_the_agent_gets_both_ways_out_and_what_comes_after_each(self):
        told, code_in_the_page = self.main("upload", "a film.mp4", "b.png")
        for part in (f"chrome://extensions/?id={pw.setup.EXTENSION}", "Allow access to file URLs", str(Path("a film.mp4").absolute()),
                     str(Path("b.png").absolute()), "right away", "pw listen next upload", "pw open"):
            self.assertIn(part, told)
        self.assertNotIn("in the page now", told, "nobody can see this browser")
        self.assertIn("filechooser", code_in_the_page.call_args.args[0])

    def test_a_script_that_adds_a_file_gets_the_same_help(self):
        self.assertIn("and choose\nthe file", self.main("run-code", "async page => {}")[0])

    def test_a_page_about_this_error_and_other_failures_get_none(self):
        for args, code, output in ((("snapshot",), 0, self.REFUSED), (("upload", "a.png"), 1, "Error: No file chooser visible")):
            with self.subTest(args):
                told, code_in_the_page = self.main(*args, code=code, output=output)
                self.assertNotIn("chrome://extensions", told)
                code_in_the_page.assert_not_called()


class ArgumentTests(PrivateState):
    def test_missing_node_cli_error_has_recovery_instructions(self):
        with mock.patch.object(pw.shutil, "which", return_value=None):
            with self.assertRaises(pw.PwError) as caught:
                pw._cli_base({})
        self.assertIn("Node.js", str(caught.exception))
        self.assertIn("pw setup", str(caught.exception))

    def test_the_tested_playwright_cli_is_installed_once_and_started_without_npx(self):
        program = self.root / "cli/playwright-cli.js"

        def install(_env):
            program.parent.mkdir()
            program.write_text("")

        with mock.patch.object(pw.setup, "cli_program", return_value=program), \
                mock.patch.object(pw.shutil, "which", side_effect=lambda name, **_: f"/bin/{name}"), \
                mock.patch.object(pw.setup, "install_cli", side_effect=install) as installing:
            with self.assertRaisesRegex(pw.PwError, "not installed yet"):
                pw._cli_base({}, install=False)
            installing.assert_not_called()
            for _ in range(2):
                self.assertEqual(pw._cli_base({}), ["/bin/node", str(program)])
            installing.assert_called_once()

    def test_grouped_aliases(self):
        self.assertEqual(pw.translate_alias(["tab", "list"]), ["tab-list"])
        self.assertEqual(
            pw.translate_alias(["--json", "trace", "start"]),
            ["--json", "tracing-start"],
        )

    def test_unknown_command_passes_through(self):
        self.assertEqual(
            pw.translate_alias(["mousewheel", "0", "800"]), ["mousewheel", "0", "800"]
        )

    def test_screenshot_gets_unique_absolute_output(self):
        with tempfile.TemporaryDirectory() as directory:
            prepared, path = pw.prepared_screenshot(
                ["screenshot", "e12"], "test", {"PW_OUTPUT_DIR": directory}
            )
            self.assertTrue(path.is_absolute())
            self.assertEqual(path.parent, Path(directory).resolve())
            self.assertIn(f"--filename={path}", prepared)

    def test_screenshot_json_outputs_one_object_with_the_full_path(self):
        path = (self.root / "captures" / "page.png").resolve()
        done = subprocess.CompletedProcess([], 0, "", "")
        for args in (
            ["--session=test", "--json", "screenshot"],
            ["--session=test", "screenshot", "--json"],
        ):
            with self.subTest(args=args), \
                    mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                    mock.patch.object(pw, "_refuse_sandbox"), \
                    mock.patch.object(pw, "_turn", return_value=contextlib.nullcontext()), \
                    mock.patch.object(pw, "prepared_screenshot", return_value=(args, path)), \
                    mock.patch.object(pw, "run_visible", return_value=done), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(pw._main(args), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report, {
                "result": f"- [Screenshot of viewport]({path})",
                "path": str(path),
            })
            self.assertEqual(output.getvalue().count("\n"), 1)

    def test_screenshot_without_json_keeps_human_readable_output(self):
        path = (self.root / "captures" / "page.png").resolve()
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                mock.patch.object(pw, "_refuse_sandbox"), \
                mock.patch.object(pw, "_turn", return_value=contextlib.nullcontext()), \
                mock.patch.object(pw, "prepared_screenshot", return_value=(["--session=test", "screenshot"], path)), \
                mock.patch.object(pw, "run_visible", return_value=done), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(pw._main(["--session=test", "screenshot"]), 0)
        self.assertEqual(output.getvalue(), f"Screenshot: {path}\n")

    def test_output_folder_that_cannot_be_made_is_one_clear_error(self):
        blocker = self.root / "blocker"
        blocker.write_text("a file, not a folder", encoding="utf-8")
        folder = (blocker / "sub").resolve()
        with self.assertRaises(pw.PwError) as caught:
            pw.prepared_screenshot(
                ["screenshot", "--output", str(folder / "page.png")], "test", {}
            )
        self.assertIn(str(folder), str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))
        with mock.patch.object(pw, "_load_pillow"), self.assertRaises(pw.PwError) as caught:
            pw.observe(["--output", str(folder), "--duration", "1s"], "test", {})
        self.assertIn(str(folder), str(caught.exception))
        self.assertNotIn("\n", str(caught.exception))
        # A folder that exists, but that we may not look into.
        with mock.patch.object(pw, "_load_pillow"), \
                mock.patch.object(Path, "exists", side_effect=PermissionError(13, "Permission denied")):
            for start in (lambda: pw.prepared_screenshot(["screenshot", "--output", "/shut/page.png"], "test", {}),
                          lambda: pw.observe(["--output", "/shut", "--duration", "1s"], "test", {})):
                with self.assertRaisesRegex(pw.PwError, "shut: Permission denied"):
                    start()
        # In an agent sandbox the blocked-folder advice still comes instead.
        with mock.patch.object(
            pw.setup, "blocked_folder", return_value="pw has no access. Leave the sandbox."
        ), self.assertRaisesRegex(pw.PwError, "Leave the sandbox"):
            pw.prepared_screenshot(
                ["screenshot", "--output", str(folder / "page.png")], "test", {}
            )

    def test_screenshot_expands_tilde_in_passed_argument(self):
        home = self.root / "home"
        home.mkdir()
        target = (home / "page.png").resolve()
        with mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}):
            for args in (
                ["screenshot", "--output=~/page.png"],
                ["screenshot", "--output", "~/page.png"],
                ["screenshot", "--filename=~/page.png"],
            ):
                with self.subTest(args=args):
                    prepared, path = pw.prepared_screenshot(args, "test", {})
                    self.assertEqual(path, target)
                    self.assertIn(f"--filename={target}", prepared)
            target.write_bytes(b"png")
            for args in (
                ["screenshot", "--output=~/page.png"],
                ["screenshot", "--output", "~/page.png"],
                ["screenshot", "--filename=~/page.png"],
            ):
                with self.subTest(existing=args), self.assertRaisesRegex(pw.PwError, "overwrite"):
                    pw.prepared_screenshot(args, "test", {})

    @unittest.skipIf(WINDOWS, "there the temporary folder is this person's already")
    def test_only_the_person_can_read_what_is_saved_in_the_shared_temporary_folder(self):
        with mock.patch.object(pw.tempfile, "gettempdir", return_value=str(self.root)):
            folder = self.root / f"pw-{os.getuid()}"
            for before in (None, 0o755):
                with self.subTest(before=before):
                    if before:
                        folder.chmod(before)
                    _, path = pw.prepared_screenshot(["screenshot"], "test", {})
                    self.assertEqual(path.parent, (folder / "test").resolve())
                    self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            with mock.patch.object(pw.os, "getuid", return_value=os.getuid() + 1), \
                    self.assertRaisesRegex(pw.PwError, "PW_OUTPUT_DIR"):
                folder.rename(self.root / f"pw-{os.getuid()}")  # as if somebody else had made ours
                pw.prepared_screenshot(["screenshot"], "test", {})

    @unittest.skipIf(WINDOWS, "there the temporary folder is this person's already")
    def test_a_link_somebody_left_in_the_shared_temporary_folder_is_not_followed(self):
        (self.root / "theirs").mkdir()
        with mock.patch.object(pw.tempfile, "gettempdir", return_value=str(self.root)):
            for target in ("theirs", "nowhere"):
                link = self.root / f"pw-{os.getuid()}"
                link.symlink_to(self.root / target)
                with self.subTest(target=target), self.assertRaisesRegex(pw.PwError, "PW_OUTPUT_DIR"):
                    pw.prepared_screenshot(["screenshot"], "test", {})
                link.unlink()

    def test_upstream_output_goes_to_a_private_folder_not_the_working_one(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {"PW_OUTPUT_DIR": directory}
            with mock.patch.object(pw, "_cli_base", return_value=["node"]), \
                    mock.patch.object(pw.subprocess, "run") as run:
                pw.run_upstream(["snapshot"], "test", env)
            output = Path(run.call_args.kwargs["env"]["PLAYWRIGHT_MCP_OUTPUT_DIR"])
            self.assertEqual(output, Path(directory).resolve() / "cli")
            if not WINDOWS:
                self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            self.assertNotIn("PLAYWRIGHT_MCP_OUTPUT_DIR", env)
            chosen = {"PW_OUTPUT_DIR": directory, "PLAYWRIGHT_MCP_OUTPUT_DIR": "/elsewhere"}
            with mock.patch.object(pw, "_cli_base", return_value=["node"]), \
                    mock.patch.object(pw.subprocess, "run") as run:
                pw.run_upstream(["snapshot"], "test", chosen)
            self.assertEqual(run.call_args.kwargs["env"]["PLAYWRIGHT_MCP_OUTPUT_DIR"], "/elsewhere")

    def test_attach_that_never_connects_stops_with_install_help(self):
        with (
            mock.patch.object(pw, "_session_is_open", return_value=False),
            mock.patch.object(pw, "run_upstream",
                              side_effect=subprocess.TimeoutExpired(["attach"], 60)) as run,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = pw.managed_open(["open"], "test", {})
        self.assertEqual(code, 1)
        self.assertEqual(run.call_args.kwargs["timeout"], pw.ATTACH_TIMEOUT_SECONDS)
        self.assertIn("did not connect within 60s", errors.getvalue())
        self.assertIn(pw.EXTENSION_INSTALL_URL, errors.getvalue())

    def test_failed_attach_points_to_the_extension_and_profile(self):
        failed = subprocess.CompletedProcess([], 1, "", "upstream detail")
        with (
            mock.patch.object(pw, "_session_is_open", return_value=False),
            mock.patch.object(pw, "run_upstream", return_value=failed),
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = pw.managed_open(["open"], "test", {})
        self.assertEqual(code, 1)
        message = errors.getvalue()
        self.assertIn(pw.EXTENSION_INSTALL_URL, message)
        self.assertIn("profile you used last", message)
        self.assertNotIn("upstream detail", message)

    def test_attach_timeout_is_configurable(self):
        self.assertEqual(pw._attach_timeout({"PW_ATTACH_TIMEOUT": "5"}), 5.0)
        for bad in ("0", "-3", "soon", "nan"):
            self.assertEqual(pw._attach_timeout({"PW_ATTACH_TIMEOUT": bad}), pw.ATTACH_TIMEOUT_SECONDS)

    def test_timed_out_command_stops_every_process_it_started(self):
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "child.pid"
            script = ("import subprocess, sys, time; sleeper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                      f"open({str(pid_file)!r}, 'w').write(str(sleeper.pid)); time.sleep(60)")
            env = {**new_computer(Path(directory)), "PW_OUTPUT_DIR": directory}
            with (
                mock.patch.object(pw, "_cli_base", return_value=[sys.executable, "-c", script]),
                mock.patch.object(pw, "_lock_root", return_value=Path(directory)),
                self.assertRaises(subprocess.TimeoutExpired),
            ):
                pw.run_upstream(["snapshot"], "test", env, capture=True, timeout=3 if WINDOWS else 1)
            child = int(pid_file.read_text())
            for _ in range(50):
                if not pw.system.running(child):
                    break
                time.sleep(0.1)
            else:
                os.kill(child, 9)
                self.fail("the timed-out command left its child process running")

    def test_managed_attach_suppresses_upstream_output(self):
        attached = subprocess.CompletedProcess([], 0, "sensitive upstream output", "")
        with (
            mock.patch.object(pw, "_session_is_open", return_value=False),
            mock.patch.object(pw, "run_upstream", return_value=attached) as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            code = pw.managed_open(["open"], "test", {})
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), "Attached session: test\n")
        self.assertTrue(run.call_args.kwargs["capture"])

    def test_standalone_open_does_not_attempt_extension_attach(self):
        opened = subprocess.CompletedProcess([], 0, "Own browser launched", "")
        env = {"PW_BROWSER_MODE": "standalone"}
        with (
            mock.patch.object(pw, "_session_is_open", return_value=False),
            mock.patch.object(pw, "run_upstream") as attach,
            mock.patch.object(pw, "run_visible", return_value=opened) as run,
        ):
            code = pw.managed_open(["open", "https://example.com"], "fresh-skill", env)
        self.assertEqual(code, 0)
        attach.assert_not_called()
        run.assert_called_once_with(["open", "https://example.com"], "fresh-skill", env)

    def test_standalone_environment_drops_chrome_pairing(self):
        with tempfile.TemporaryDirectory() as directory:
            env = pw.prepared_environment({
                "PW_BROWSER_MODE": "standalone",
                "PWTEST_SOCKETS_DIR": directory,
                "PLAYWRIGHT_MCP_EXTENSION_TOKEN": "not-a-real-token",
                "PLAYWRIGHT_MCP_EXTENSION_TOKEN_FILE": "/do/not/read.env",
            })
            self.assertNotIn("PLAYWRIGHT_MCP_EXTENSION_TOKEN", env)
            self.assertNotIn("PLAYWRIGHT_MCP_EXTENSION_TOKEN_FILE", env)

    def test_standalone_doctor_does_not_request_chrome_extension_token(self):
        with tempfile.TemporaryDirectory() as directory:
            source = {
                "PW_BROWSER_MODE": "standalone",
                "PWTEST_SOCKETS_DIR": directory,
            }
            with (
                mock.patch.object(pw, "_cli_base", return_value=["playwright-cli"]),
                mock.patch.object(pw.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "0.1.19", "")),
                mock.patch.object(pw, "_load_pillow", side_effect=pw.PwError("Pillow not installed")),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                pw.doctor(["--json"], "isolated", source)
            parsed = json.loads(out.getvalue())
            self.assertEqual(parsed["browserMode"], "standalone")
            self.assertEqual(parsed["extensionToken"], "not-required")
            self.assertFalse(any("extension token" in item.lower() for item in parsed["warnings"]))

    def test_doctor_says_first_whether_setup_is_done(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / ".local/bin"
            folder.mkdir(parents=True)
            source = {"PW_BROWSER_MODE": "standalone", "PWTEST_SOCKETS_DIR": directory, "PLAYWRIGHT_MCP_EXECUTABLE_PATH": sys.executable}

            def said() -> tuple[int, list[str], str]:
                with (
                    mock.patch.object(pw, "_cli_base", return_value=["playwright-cli"]),
                    mock.patch.object(pw.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "0.1.19", "")),
                    mock.patch.object(pw, "_load_pillow", return_value=(mock.Mock(__version__="11"), None, None, None)),
                    mock.patch.object(pw.setup.Path, "home", return_value=Path(directory)),
                    mock.patch.dict(os.environ, new_computer(Path(directory))),
                    contextlib.redirect_stdout(io.StringIO()) as out,
                    contextlib.redirect_stderr(io.StringIO()) as err,
                ):
                    code = pw.doctor([], "ready", source)
                return code, out.getvalue().splitlines(), err.getvalue()

            code, lines, problems = said()
            self.assertEqual((code, lines[0]), (0, "It works, but setup is not finished. Run `pw setup`."))
            self.assertIn("not linked", problems)
            pw.setup._install_command(folder / "pw")
            code, lines, problems = said()
            typed = "~/.local/bin/pw" if WINDOWS else folder / "pw"
            self.assertEqual((code, lines[:2], problems), (0, ["Ready. Setup is done.", f"Command: {typed}"], ""))
            source["PLAYWRIGHT_MCP_EXECUTABLE_PATH"] = "/absent/test-browser"
            code, lines, problems = said()
            self.assertEqual((code, lines[0], "Google Chrome is missing" in problems), (1, "Not ready. Run `pw setup`.", True))

    def test_doctor_missing_cli_and_browser_report_recoverable_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            source = {"PW_BROWSER_MODE": "standalone", "PWTEST_SOCKETS_DIR": directory}
            with (
                mock.patch.object(pw, "_cli_base", side_effect=pw.PwError("Playwright CLI is not installed yet.")),
                mock.patch.object(pw, "_load_pillow", side_effect=pw.PwError("Pillow not installed")),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = pw.doctor(["--json"], "recover", source)
            report = json.loads(out.getvalue())
            self.assertEqual(code, 1)
            self.assertEqual(report["status"], "error")
            self.assertIn("Playwright CLI is not installed yet.", report["errors"])
            self.assertEqual(report["extensionToken"], "not-required")

            source["PLAYWRIGHT_MCP_EXECUTABLE_PATH"] = "/absent/test-browser"
            with (
                mock.patch.object(pw, "_cli_base", return_value=["playwright-cli"]),
                mock.patch.object(pw.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "0.1.19", "")),
                mock.patch.object(pw, "_load_pillow", side_effect=pw.PwError("Pillow not installed")),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = pw.doctor(["--json"], "recover", source)
            report = json.loads(out.getvalue())
            self.assertEqual(code, 1)
            self.assertTrue(any("Google Chrome is missing" in error for error in report["errors"]))

            source["PLAYWRIGHT_MCP_EXECUTABLE_PATH"] = sys.executable
            with (
                mock.patch.object(pw, "_cli_base", return_value=["playwright-cli"]),
                mock.patch.object(pw.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "0.1.19", "")),
                mock.patch.object(pw, "_load_pillow", side_effect=pw.PwError("Pillow not installed")),
                mock.patch.object(pw.setup, "has_pillow", return_value=False),  # this computer may have its own
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = pw.doctor(["--json"], "recover", source)
            report = json.loads(out.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(report["status"], "ready")
            self.assertIsNone(report["pillowVersion"])

    def test_invalid_browser_mode_fails_closed(self):
        with self.assertRaisesRegex(pw.PwError, "PW_BROWSER_MODE"):
            pw.prepared_environment({"PW_BROWSER_MODE": "unclear"})

    def test_custom_global_flags_are_preserved(self):
        self.assertEqual(
            pw._custom_args(["--json", "observe", "--duration", "1s"], 1),
            ["--json", "--duration", "1s"],
        )


class ConfigurationTests(unittest.TestCase):
    def test_token_file_is_data_not_shell(self):
        with tempfile.TemporaryDirectory() as directory:
            valid = Path(directory) / "valid.env"
            valid.write_text(
                "PLAYWRIGHT_MCP_EXTENSION_TOKEN=" + "a" * 43 + "\n", encoding="utf-8"
            )
            self.assertEqual(pw._read_token(valid), "a" * 43)

            invalid = Path(directory) / "invalid.env"
            invalid.write_text("touch /tmp/should-not-run\n", encoding="utf-8")
            with self.assertRaises(pw.PwError):
                pw._read_token(invalid)

    def test_doctor_gives_recovery_steps_for_a_damaged_token_without_blame_for_chrome(self):
        for damaged in (b"PLAYWRIGHT_MCP_EXTENSION_TOKEN=secret-token-value\n", b"",
                        b"secret-token-value", b"PLAYWRIGHT_MCP_EXT", b"\xff\xfesecret-token-value"):
            with self.subTest(damaged=damaged):
                self.doctor_finds_a_damaged_token(damaged)

    def doctor_finds_a_damaged_token(self, damaged: bytes):
        with tempfile.TemporaryDirectory() as directory:
            token_file = Path(directory) / "chrome.env"
            token_file.write_bytes(damaged)
            source = {"PWTEST_SOCKETS_DIR": directory}
            with (
                mock.patch.object(pw, "_cli_base", side_effect=pw.PwError("Playwright CLI is not installed yet.")),
                mock.patch.object(pw, "chrome_token_file", return_value=token_file),
                mock.patch.object(pw.system, "chrome", return_value=sys.executable),
                mock.patch.object(pw, "_load_pillow", side_effect=pw.PwError("Pillow not installed")),
                mock.patch.object(pw.setup, "private_python", return_value=Path(sys.executable)),
                mock.patch.object(pw.setup, "has_pillow", return_value=False),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                code = pw.doctor(["--json"], "recover", source)

            output = out.getvalue()
            report = json.loads(output)
            self.assertEqual(code, 1)
            self.assertEqual(report["extensionToken"], "invalid")
            self.assertTrue(any("pw pair" in error and "pw unpair" in error for error in report["errors"]))
            self.assertFalse(any("Google Chrome is missing" in error for error in report["errors"]))
            self.assertNotIn("secret-token-value", output)

    def test_output_redacts_extension_tokens(self):
        token = "a" * 43
        text = f"https://example.test/connect?token={token}&client=x"
        redacted = pw._redact(text, {"PLAYWRIGHT_MCP_EXTENSION_TOKEN": token})
        self.assertNotIn(token, redacted)
        self.assertIn("token=<redacted>", redacted)


class InteractionTests(unittest.TestCase):
    def test_only_actionability_timeouts_are_fallback_candidates(self):
        actionable = subprocess.CompletedProcess(
            [],
            1,
            "",
            "TimeoutError: waiting for element to be visible, enabled and stable",
        )
        missing = subprocess.CompletedProcess(
            [], 1, "", "TimeoutError: waiting for locator('aria-ref=e1')"
        )
        self.assertTrue(pw._actionability_timeout(actionable))
        self.assertFalse(pw._actionability_timeout(missing))

    def test_guarded_click_falls_back_after_actionability_timeout(self):
        initial = subprocess.CompletedProcess(
            [],
            1,
            "",
            "TimeoutError: waiting for element to be visible, enabled and stable",
        )
        fallback = subprocess.CompletedProcess(
            [],
            0,
            '{"status":"clicked","method":"center-point-fallback","point":{"x":10,"y":20}}',
            "",
        )
        with (
            mock.patch.object(pw, "run_upstream", return_value=initial),
            mock.patch.object(pw, "_run_generated_code", return_value=fallback) as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            code = pw.guarded_click(["click", "f2e71"], "test", {})
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), "Click: center-point fallback (10.0, 20.0)\n")
        generated = run.call_args.args[0]
        self.assertIn("aria-ref=", generated)
        self.assertIn("elementsFromPoint", generated)
        self.assertIn("target center is not hittable", generated)
        self.assertIn("page.mouse.move", generated)
        self.assertIn("page.mouse.down", generated)
        self.assertIn("page.mouse.up", generated)
        self.assertIn("element.boundingBox()", generated)
        self.assertIn("handle.ownerFrame()", generated)
        self.assertIn("frame.frameElement()", generated)
        self.assertIn("target frame is covered", generated)

    def test_a_click_that_the_page_has_not_answered_is_never_repeated(self):
        ready = "- waiting for element to be visible, enabled and stable\n- element is visible, enabled and stable\n"
        pressed = f"TimeoutError: Timeout 5000ms exceeded.\n- attempting click action\n{ready}- performing click action\n"
        logs = {
            pressed: False,
            f"{pressed}- click action done\n- waiting for scheduled navigations to finish\n": False,
            f"{pressed}- <div></div> intercepts pointer events\n": True,
            f"{pressed}- <div></div> intercepts pointer events\n- retrying click action\n{ready}": True,
            f"{pressed}- <div></div> intercepts pointer events\n- retrying click action\n{ready}- performing click action\n": False,
        }
        for log, again in logs.items():
            with (
                self.subTest(log=log),
                mock.patch.object(pw, "run_upstream", return_value=subprocess.CompletedProcess([], 1, log, "")),
                mock.patch.object(pw, "_run_generated_code", return_value=subprocess.CompletedProcess([], 0, "{}", "")) as run,
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                code = pw.guarded_click(["click", "e1"], "test", {})
                self.assertEqual((run.called, code), (again, 0 if again else 1))
                self.assertEqual("before you click again" in errors.getvalue(), not again)

    def test_a_reload_needs_a_page_that_has_forgotten_its_form(self):
        def answer(code, text=""):
            return mock.Mock(return_value=subprocess.CompletedProcess([], code, text, ""))
        late = mock.Mock(side_effect=subprocess.TimeoutExpired("pw", 15))
        alert = answer(1, "Error: Tool does not handle the modal state.")
        for run, goes_on in ((answer(0), True), (alert, True), (answer(1, "Error: gone"), False), (late, False)):
            with (
                self.subTest(goes_on=goes_on),
                mock.patch.object(pw, "_run_generated_code", run),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(pw._forget_form("test", {}), goes_on)
                self.assertEqual("Not reloaded" in errors.getvalue(), not goes_on)

    def test_guarded_click_accepts_trailing_json_without_printing_usage(self):
        args = ["click", "e12", "--json"]
        result = subprocess.CompletedProcess([], 0, '{"status":"clicked"}\n', "")
        with (
            mock.patch.object(pw, "run_upstream", return_value=result) as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = pw.guarded_click(args, "test", {})
        self.assertEqual(errors.getvalue(), "")
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), result.stdout)
        run.assert_called_once_with(args, "test", {}, capture=True)

    def test_guarded_click_returns_json_for_fallback_with_either_flag_position(self):
        initial = subprocess.CompletedProcess(
            [], 1, "", "TimeoutError: waiting for element to be visible, enabled and stable"
        )
        fallback = subprocess.CompletedProcess([], 0, '{"method":"center-point-fallback"}', "")
        for args in (["--json", "click", "e12"], ["click", "e12", "--json"]):
            with (
                self.subTest(args=args),
                mock.patch.object(pw, "run_upstream", return_value=initial),
                mock.patch.object(pw, "_run_generated_code", return_value=fallback),
                contextlib.redirect_stdout(io.StringIO()) as output,
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(pw.guarded_click(args, "test", {}), 0)
                self.assertEqual(errors.getvalue(), "")
                self.assertEqual(json.loads(output.getvalue()), json.loads(fallback.stdout))

    def test_guarded_click_silently_defers_unknown_options_to_playwright(self):
        result = subprocess.CompletedProcess([], 0, "", "")
        with (
            mock.patch.object(pw, "run_upstream", return_value=result) as run,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertIsNone(pw.guarded_click(["click", "e12", "--unknown"], "test", {}))
            self.assertIsNone(pw.guarded_click(["click", "e12", "--mod=Shift"], "test", {}))
        self.assertEqual(errors.getvalue(), "")
        run.assert_not_called()

    def test_guarded_click_does_not_fallback_for_other_failures(self):
        failure = subprocess.CompletedProcess([], 1, "", "target not found")
        with (
            mock.patch.object(pw, "run_upstream", return_value=failure),
            mock.patch.object(pw, "_run_generated_code") as run,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            code = pw.guarded_click(["click", "e1"], "test", {})
        self.assertEqual(code, 1)
        run.assert_not_called()

    def test_replace_uses_keyboard_replacement_and_optional_submit(self):
        result = subprocess.CompletedProcess(
            [], 0, '{"status":"replaced","submitted":true}', ""
        )
        with (
            mock.patch.object(pw, "_run_generated_code", return_value=result) as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            code = pw.replace(["f1e3", "0", "--submit"], "test", {})
        self.assertEqual(code, 0)
        self.assertEqual(output.getvalue(), "Replaced text and submitted.\n")
        generated = run.call_args.args[0]
        self.assertIn("element.clear()", generated)
        self.assertIn("target did not clear before replacement; try `pw fill`", generated)
        self.assertIn("keyboard.type", generated)
        self.assertIn("keyboard.press('Enter')", generated)
        self.assertIn("target is not text-editable", generated)
        self.assertIn("root.activeElement", generated)
        self.assertIn("target did not retain focus", generated)
        self.assertIn("aria-readonly", generated)
        self.assertLess(
            generated.index("element.clear()"),
            generated.index("keyboard.type"),
        )

    def test_replace_refuses_date_and_time_fields_before_clearing(self):
        code, _, generated = self._replace(["f1e3", "2026-12-25"])
        self.assertEqual(code, 0)
        self.assertIn("['date', 'time', 'datetime-local', 'month', 'week']", generated)
        self.assertIn("use `pw fill`", generated)
        self.assertLess(generated.index("dateInputs"), generated.index("element.clear()"))

    def _replace(self, args):
        result = subprocess.CompletedProcess(
            [], 0, '{"status":"replaced","submitted":false}', ""
        )
        with (
            mock.patch.object(pw, "_run_generated_code", return_value=result) as run,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            code = pw.replace(args, "test", {})
        return code, output.getvalue(), run.call_args.args[0]

    def test_replace_types_text_that_starts_with_a_minus(self):
        for text in ("-draft", "-5%", "--foo", "-1", "- item"):
            with self.subTest(text=text):
                code, _, generated = self._replace(["f1e3", text])
                self.assertEqual(code, 0)
                self.assertIn(f'"text":{json.dumps(text)}', generated)

    def test_replace_options_work_around_the_text_and_after_separator(self):
        for args, text, submitted, as_json in (
            (["--submit", "f1e3", "-draft"], "-draft", True, False),
            (["f1e3", "--submit", "-draft"], "-draft", True, False),
            (["f1e3", "-draft", "--submit"], "-draft", True, False),
            (["f1e3", "-draft", "--json"], "-draft", False, True),
            (["f1e3", "-5%", "--submit", "--json"], "-5%", True, True),
            (["f1e3", "--", "--submit"], "--submit", False, False),
            (["--json", "f1e3", "--", "-draft"], "-draft", False, True),
        ):
            with self.subTest(args=args):
                code, output, generated = self._replace(args)
                self.assertEqual(code, 0)
                self.assertIn(f'"text":{json.dumps(text)}', generated)
                self.assertIn(f'"submit":{"true" if submitted else "false"}', generated)
                if as_json:
                    self.assertEqual(json.loads(output), {"status": "replaced", "submitted": False})
                else:
                    self.assertEqual(
                        output, "Replaced text and submitted.\n" if submitted else "Replaced text.\n"
                    )

    def test_replace_help_works_before_between_and_after_the_text(self):
        for args in (
            ["--help"], ["-h"], ["f1e3", "--help"], ["f1e3", "-h"],
            ["f1e3", "--help", "hello"], ["f1e3", "hello", "--help"], ["--submit", "f1e3", "-h"],
            ["f1e3", "-draft", "--help"], ["f1e3", "-draft", "-h"],
        ):
            with self.subTest(args=args), \
                    mock.patch.object(pw, "_run_generated_code") as run, \
                    contextlib.redirect_stdout(io.StringIO()) as output, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    pw.replace(args, "test", {})
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn("pw replace", output.getvalue())
            run.assert_not_called()

    def test_replace_refuses_missing_text_and_unknown_arguments(self):
        for args in (
            ["f1e3"], ["f1e3", "--submit"], ["--bogus", "f1e3", "hello"], ["f1e3", "hello", "extra"],
        ):
            with self.subTest(args=args), \
                    mock.patch.object(pw, "_run_generated_code") as run, \
                    contextlib.redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as stopped:
                    pw.replace(args, "test", {})
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("error:", errors.getvalue())
            run.assert_not_called()

    def test_main_does_not_treat_text_after_separator_as_help(self):
        result = subprocess.CompletedProcess(
            [], 0, '{"status":"replaced","submitted":false}', ""
        )
        for argv, text in (
            (["--session=test", "replace", "e7", "-draft"], "-draft"),
            (["--session=test", "replace", "e7", "--", "--help"], "--help"),
            (["--session=test", "replace", "e7", "--", "--session=other"], "--session=other"),
        ):
            with self.subTest(argv=argv), \
                    mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                    mock.patch.object(pw, "_refuse_sandbox"), \
                    mock.patch.object(pw, "_turn", return_value=contextlib.nullcontext()), \
                    mock.patch.object(pw, "_run_generated_code", return_value=result) as run, \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                code = pw._main(argv)
            self.assertEqual(code, 0)
            self.assertEqual(output.getvalue(), "Replaced text.\n")
            self.assertIn(f'"text":{json.dumps(text)}', run.call_args.args[0])

    def test_main_shows_replace_help_after_minus_prefixed_text(self):
        for args in (["replace", "e7", "-draft", "--help"], ["replace", "e7", "-draft", "-h"]):
            with self.subTest(args=args), \
                    mock.patch.object(pw, "prepared_environment", side_effect=AssertionError("must not start")), \
                    mock.patch.object(pw, "_run_generated_code", side_effect=AssertionError("must not start")), \
                    contextlib.redirect_stdout(io.StringIO()) as output, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    pw._main(args)
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn("pw replace", output.getvalue())

    def test_generated_code_file_is_private_and_removed(self):
        observed = {}

        def inspect_file(args, _session, _env, *, capture):
            self.assertTrue(capture)
            path = Path(next(arg.split("=", 1)[1] for arg in args if arg.startswith("--filename=")))
            observed["path"] = path
            observed["mode"] = 0o600 if WINDOWS else pw.stat.S_IMODE(path.stat().st_mode)
            observed["content"] = path.read_text(encoding="utf-8")
            return subprocess.CompletedProcess([], 0, "{}", "")

        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.object(pw, "run_upstream", side_effect=inspect_file):
                pw._run_generated_code("secret", "test", {"PW_OUTPUT_DIR": directory})
            self.assertEqual(observed["mode"], 0o600)
            self.assertEqual(observed["content"], "secret")
            self.assertFalse(observed["path"].exists())


class ObservationTests(unittest.TestCase):
    def test_missing_pillow_points_to_setup_and_not_to_the_persons_python(self):
        original_import = __import__

        def deny_pillow(name, *args, **kwargs):
            if name == "PIL":
                raise ModuleNotFoundError("No module named 'PIL'")
            return original_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=deny_pillow):
            with self.assertRaises(pw.PwError) as caught:
                pw._load_pillow()
        message = str(caught.exception)
        self.assertIn("pw setup", message)
        self.assertIn("Every other command works without it", message)
        self.assertNotIn("pip install", message)

    def _options(self, **overrides):
        values = {
            "duration": 10.0,
            "click": None,
            "every": None,
            "fps": None,
            "max_frames": 120,
            "frames_per_sheet": 24,
            "columns": 4,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_schedule_includes_zero_and_excludes_duration(self):
        interval, count = pw._observe_schedule(self._options(duration=1.0, every=0.25))
        self.assertEqual(interval, 0.25)
        self.assertEqual(count, 4)

    def test_click_adds_a_final_frame_even_for_one_interval(self):
        self.assertEqual(pw._observe_schedule(self._options(duration=1.0)), (1.0, 1))
        self.assertEqual(pw._observe_schedule(self._options(duration=1.0, click="e12")), (1.0, 2))
        self.assertEqual(pw._observe_schedule(self._options(duration=1.5, click="e12")), (1.0, 3))

    @unittest.skipUnless(shutil.which("node"), "Node.js required")
    def test_slow_first_screenshot_still_leaves_a_frame_after_the_click(self):
        code = pw._capture_code({
            "click": "#go", "durationMs": 1000, "intervalMs": 1000, "frameCount": 2, "framesDir": ".",
        })
        # Advance a fake clock during the first screenshot instead of relying on a slow browser.
        script = """
        let now = 0, clicked = false;
        const pictures = [];
        Date.now = () => now;
        const page = {
          locator: () => ({ count: () => 1, click: async () => { clicked = true; } }),
          screenshot: () => { pictures.push(clicked); now += 1500; },
          url: () => 'about:blank',
          viewportSize: () => null
        };
        """ + f"({code})(page).then(result => console.log(JSON.stringify([pictures, result.frames])));"
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        pictures, frames = json.loads(result.stdout)
        self.assertEqual(pictures, [False, True])
        self.assertEqual([frame["scheduledMs"] for frame in frames], [0, 1000])

    def test_final_click_frame_counts_towards_the_limit(self):
        with self.assertRaises(pw.PwError):
            pw._observe_schedule(self._options(duration=1.0, click="e12", max_frames=1))

    def test_schedule_fails_before_exceeding_cap(self):
        with self.assertRaises(pw.PwError):
            pw._observe_schedule(self._options(duration=10.0, fps=30.0, max_frames=120))

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "needs Pillow: python3 -m pip install Pillow")
    def test_frames_get_equal_area_whatever_the_shape_of_the_page(self):
        from PIL import Image

        def tile(width, height):
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "frame.png"
                Image.new("RGB", (width, height), "white").save(path)
                sheet = pw._contact_sheets([{"filename": str(path), "startedMs": 0}], Path(directory), 24, 4)[0]
                with Image.open(sheet) as image:
                    return image.width, image.height - 28

        wide, phone = tile(1280, 720), tile(1080, 2200)
        self.assertAlmostEqual(wide[0] * wide[1], pw.TILE_AREA, delta=600)
        self.assertAlmostEqual(phone[0] * phone[1], pw.TILE_AREA, delta=600)
        self.assertEqual(tile(200, 100), (200, 100))
        self.assertLessEqual(max(tile(4000, 40)), pw.TILE_SIDE)

    def test_observe_can_click_what_it_watches(self):
        options = pw._observe_parser().parse_args(["--click", "e12", "--duration", "2s"])
        self.assertEqual((options.click, options.target), ("e12", None))
        self.assertIsNone(pw._observe_parser().parse_args(["e12"]).click)

    def test_capture_code_preserves_ref_targeting(self):
        code = pw._capture_code(
            {
                "target": "e12",
                "durationMs": 1000,
                "intervalMs": 250,
                "frameCount": 4,
                "framesDir": "/tmp/x",
            }
        )
        self.assertIn("aria-ref=", code)
        self.assertIn("page.screenshot", code)
        self.assertIn("clip: bounds", code)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "needs Pillow: python3 -m pip install Pillow")
    def test_contact_sheet_maps_every_frame(self):
        Image, _, _, _ = pw._load_pillow()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            frames = []
            for index, size in enumerate(((160, 90), (90, 160), (120, 120))):
                path = root / f"frame-{index}.png"
                Image.new("RGB", size, (index * 40, 20, 100)).save(path)
                frames.append({"filename": str(path), "startedMs": index * 500})
            sheets = pw._contact_sheets(frames, root, per_sheet=2, columns=2)
            self.assertEqual(len(sheets), 2)
            self.assertTrue(all(path.is_file() for path in sheets))
            self.assertEqual(
                [(frame["sheet"], frame["cell"]) for frame in frames],
                [(1, 1), (1, 2), (2, 1)],
            )


class ConcurrencyTests(unittest.TestCase):
    """No stopwatch: a busy machine can take a second to start a process. The first call stays in the
    browser until the test lets it go, and what the others do meanwhile is the answer."""

    FAKE_CLI = """
import os, sys, time
from pathlib import Path

if "list" in sys.argv:
    print('{"browsers": []}')
    sys.exit()
here = Path(__file__).parent
name = os.environ["FAKE_CALL"]
session = here / next(arg for arg in sys.argv if arg.startswith("--session="))
try:
    session.mkdir()
except FileExistsError:
    sys.exit("another call of this session is still in the browser")
(here / f"{name}.started").touch()
while name == "first" and not (here / "let-go").exists():
    time.sleep(0.01)
session.rmdir()
"""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        (self.folder / "fake_cli.py").write_text(self.FAKE_CLI, encoding="utf-8")

    def start(self, session: str, name: str) -> subprocess.Popen[str]:
        env = {**os.environ, **home(self.folder), "FAKE_CALL": name,
               "PW_PLAYWRIGHT_CLI": shlex.join([Path(sys.executable).as_posix(), (self.folder / "fake_cli.py").as_posix()])}
        process = subprocess.Popen([sys.executable, str(SCRIPT), f"-s={session}", "snapshot"], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.communicate)
        self.addCleanup((self.folder / "let-go").touch)  # runs before the line above, so nothing waits for ever
        return process

    def assert_done(self, process: subprocess.Popen[str]) -> None:
        output, error = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0, output + error)

    def test_same_session_serializes_and_separate_sessions_overlap(self):
        first = self.start("same", "first")
        end = time.monotonic() + 60
        while not (self.folder / "first.started").exists():
            self.assertIsNone(first.poll(), "the first call ended before it reached the browser")
            self.assertLess(time.monotonic(), end, "the first call did not reach the browser within a minute")
            time.sleep(0.01)

        second = self.start("same", "second")
        # From start to end with the first one still in the browser. The second one had as much time to get there.
        self.assert_done(self.start("other", "other"))
        (self.folder / "let-go").touch()
        self.assert_done(first)
        self.assert_done(second)
        self.assertTrue((self.folder / "second.started").exists())


if __name__ == "__main__":
    unittest.main()
