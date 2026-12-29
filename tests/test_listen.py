from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/browser-sense/scripts"
sys.path.insert(0, str(SCRIPTS))
import pw_listen as listen  # noqa: E402

PW_SPEC = importlib.util.spec_from_file_location("pw_adapter_listen", SCRIPTS / "pw.py")
assert PW_SPEC and PW_SPEC.loader
pw = importlib.util.module_from_spec(PW_SPEC)
PW_SPEC.loader.exec_module(pw)


def completed(payload: object, code: int = 0) -> SimpleNamespace:
    return SimpleNamespace(returncode=code, stdout=json.dumps(payload) + "\n", stderr="")


class FakeBridge:
    def __init__(self, root: Path, replies: list[object], default: object | None = None,
                 open_answers: list[bool] | None = None, after_call=None):
        self.replies = list(replies)
        self.default = default
        self.open_answers = list(open_answers or [])
        self.after_call = after_call
        self.codes: list[str] = []
        self.locks = 0
        self.bridge = listen.Bridge(
            session="test-session",
            root=root,
            lock=self._lock,
            run_code=self._run,
            is_open=self._is_open,
            redact=lambda text: text,
            mail=listen.Mail(root, "test-session"),
        )

    def _is_open(self) -> bool:
        return self.open_answers.pop(0) if self.open_answers else True

    @contextlib.contextmanager
    def _lock(self):
        self.locks += 1
        yield

    def _run(self, code: str):
        self.codes.append(code)
        reply = self.replies.pop(0) if self.replies or self.default is None else self.default
        if self.after_call:
            self.after_call(len(self.codes))
        return reply if isinstance(reply, SimpleNamespace) else completed(reply)


def run_main(args: list[str], bridge) -> tuple[int, list[dict], str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = listen.main(args, bridge)
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    return code, lines, stderr.getvalue()


def active_registry(root: Path, *names: str) -> None:
    listen.save_registry(root, "test-session", {
        name: {"instance": f"inst-{name}", "state": "active", "target": None} for name in names
    })


class ParserTests(unittest.TestCase):
    def test_defaults_are_agent_friendly(self):
        options = listen.parser().parse_args(["start"])
        self.assertEqual(options.name, "default")
        self.assertEqual(options.on, ["added", "text"])
        self.assertEqual(options.debounce, 0.5)
        self.assertIsNone(options.target)
        wait = listen.parser().parse_args(["next"])
        self.assertEqual(wait.timeout, 600.0)
        self.assertIsNone(wait.name)

    def test_kinds_any_and_order(self):
        self.assertEqual(listen._kinds("any"), list(listen.KINDS))
        self.assertEqual(listen._kinds("text, added"), ["added", "text"])
        with self.assertRaises(Exception):
            listen._kinds("clicks")

    def test_durations_and_timeouts(self):
        self.assertEqual(listen._duration("250ms"), 0.25)
        self.assertEqual(listen._duration("30m"), 1800.0)
        self.assertEqual(listen._debounce("0"), 0.0)
        self.assertEqual(listen._debounce("500ms"), 0.5)
        self.assertEqual(listen._debounce("2s"), 2.0)
        self.assertEqual(listen._debounce("30s"), 30.0)
        for too_long in ("31s", "500"):
            with self.assertRaisesRegex(Exception, r"30s.*500ms", msg=too_long):
                listen._debounce(too_long)
        for forever in ("0", "0.0", "0ms", "0s", "0m", "0h", "none", "never"):
            self.assertIsNone(listen.timeout(forever), forever)
        self.assertEqual(listen.timeout("5s"), 5.0)
        for bad in ("-1", "-5s", "forever", "nan", "inf"):
            with self.assertRaises(Exception, msg=bad):
                listen.timeout(bad)
        with self.assertRaises(Exception):
            listen._duration("0")

    def test_names_are_validated(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            listen.parser().parse_args(["start", "--name", "bad name"])

    def test_key_takes_an_attribute_name_and_new_at_an_end(self):
        options = listen.parser().parse_args(["start", "--key", "data-id", "--new-at", "end"])
        self.assertEqual((options.key, options.new_at), ("data-id", "end"))
        self.assertIsNone(listen.parser().parse_args(["start"]).key)
        for bad in (["--key", "data id"], ["--key", "[data-id]"], ["--key", "data-id", "--new-at", "top"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                listen.parser().parse_args(["start", *bad])

    def test_stays_duration_and_requires_match(self):
        options = listen.parser().parse_args(["start", "#status", "--match", "green", "--stays", "5m"])
        self.assertEqual(options.stays, 300.0)
        self.assertIsNone(listen.parser().parse_args(["start"]).stays)
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(io.StringIO()):
            listen.parser().parse_args(["start", "#status", "--match", "green", "--stays", "0"])
        self.assertEqual(ctx.exception.code, 2)
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeBridge(Path(directory), [])
            stderr = io.StringIO()
            with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(stderr):
                listen.main(["start", "#status", "--stays", "5m"], fake.bridge)
            self.assertEqual(ctx.exception.code, 2)
            self.assertIn("--stays requires --match", stderr.getvalue())

    def test_reload_limits_and_incompatible_options(self):
        options = listen.parser().parse_args(["start", "#order", "--reload", "5m"])
        self.assertEqual(options.reload, 300.0)
        self.assertIsNone(listen.parser().parse_args(["start"]).reload)
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeBridge(Path(directory), [])
            for args, expected in (
                (["start", "#order", "--reload", "30s"], "at least 60s"),
                (["start", "#order", "--reload", "5m", "--match", "ok", "--stays", "2m"], "--stays"),
                (["start", "#order", "--reload", "5m", "--key", "data-id"], "--key"),
                (["start", "#order", "--reload", "5m", "--on", "text"], "--on"),
                (["start", "e12", "--reload", "5m"], "CSS selector"),
            ):
                stderr = io.StringIO()
                with self.subTest(args=args), self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(stderr):
                    listen.main(args, fake.bridge)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(expected, stderr.getvalue())
            # Reject a second listener when another active listener already exists
            active_registry(Path(directory), "other")
            code, _, error = run_main(["start", "#order", "--name", "order", "--reload", "5m"], fake.bridge)
            self.assertEqual(code, 2)
            self.assertIn("without other listeners, and there is other", error)

    def test_a_long_text_is_cut_around_the_difference(self):
        self.assertEqual(listen.excerpt("short", "other"), "short")
        old, new = ("a" * 1000 + middle + "b" * 1000 for middle in ("one", "two"))
        for text, other, word in ((new, old, "two"), (old, new, "one")):
            part = listen.excerpt(text, other)
            self.assertIn(word, part)
            self.assertLessEqual(len(part), listen.MAX_TEXT)
            self.assertTrue(part.startswith("…") and part.endswith("…"))
        self.assertTrue(listen.excerpt("a" * 1000, "a" * 1000 + "gone").startswith("…"))
        self.assertTrue(listen.excerpt("a" * 1000, None).endswith("…"))

    def test_the_time_until_the_next_reload_counts_across_waits(self):
        idle = {"status": "idle"}
        loaded = {"status": "reloaded", "text": "pending", "before": "pending", "matches": True}
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(listen.time, "sleep"):
            root = Path(directory)
            for due_in, reloads in ((600, 0), (-1, 1)):
                active_registry(root, "order")
                registry = listen.load_registry(root, "test-session")
                registry["order"].update(reload_ms=600_000, last_text="pending",
                                         next_reload_at=int((time.time() + due_in) * 1000))
                listen.save_registry(root, "test-session", registry)
                fake = FakeBridge(root, [idle, *[loaded] * reloads], default=idle)
                with self.subTest(due_in=due_in):
                    self.assertEqual(run_main(["next", "order", "--timeout", "300ms"], fake.bridge)[0], listen.EXIT_TIMEOUT)
                    self.assertEqual(sum("tab.reload(" in code for code in fake.codes), reloads)
                    due = listen.load_registry(root, "test-session")["order"]["next_reload_at"] / 1000 - time.time()
                    self.assertAlmostEqual(due, 600, delta=60)

    def test_a_timeout_says_why_nothing_was_reloaded(self):
        """Also when the time is over right after the first try, as on a slow computer."""
        clock = [0.0]

        def time_is_up_after_the_reload(calls: int) -> None:
            clock[0] = 10.0 if calls > 1 else 1.0

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(listen.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(listen.time, "sleep"):
            root = Path(directory)
            active_registry(root, "order")
            registry = listen.load_registry(root, "test-session")
            registry["order"].update(reload_ms=60_000, last_text="pending", next_reload_at=0)
            listen.save_registry(root, "test-session", registry)
            fake = FakeBridge(root, [{"status": "idle"}, {"status": "held_up", "why": "somebody typed in the page"}],
                              after_call=time_is_up_after_the_reload)
            code, lines, error = run_main(["next", "order", "--timeout", "5s"], fake.bridge)
        self.assertEqual((code, lines[-1].get("not_reloaded")), (listen.EXIT_TIMEOUT, "somebody typed in the page"))
        self.assertIn("Not reloaded: somebody typed", error)

    def test_stays_needs_something_that_can_stay(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeBridge(Path(directory), [])
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = listen.main(["start", "#status", "--on", "removed", "--match", "green", "--stays", "5m"], fake.bridge)
            self.assertEqual((code, fake.codes), (1, []))
            self.assertIn("--on must include added, text or attr", stderr.getvalue())


@unittest.skipUnless(shutil.which("node"), "node is required to syntax-check generated code")
class GeneratedCodeTests(unittest.TestCase):
    def assert_parses(self, code: str) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "check.js"
            path.write_text(f"const fn = ({code});\n", encoding="utf-8")
            result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_all_generated_functions_parse(self):
        self.assert_parses(listen.install_code({"name": "inbox", "target": "e12", "on": ["added"]}))
        self.assert_parses(listen.install_code({"name": "chat", "target": "#m", "on": ["added", "text"],
                                                "key": "data-id", "newAt": "end", "maxKeys": 10}))
        self.assert_parses(listen.poll_code({"expect": [{"name": "inbox", "instance": "x"}]}))
        self.assert_parses(listen.reload_code({"name": "order", "instance": "x", "target": "#order"}))
        self.assert_parses(listen.list_code())
        self.assert_parses(listen.stop_code(["inbox"]))
        self.assert_parses(listen.stop_code(None))

    def run_match(self, pattern: str, *messages: str) -> dict:
        # Drive the installed observer without needing a browser binary.
        config = {"name": "test", "on": ["added"], "match": pattern,
                  "maxQueue": 20, "maxText": 1000}
        harness = """
            global.window = {addEventListener() {}};
            global.location = {href: 'about:blank'};
            global.MutationObserver = class {
                constructor(callback) { this.callback = callback; }
                observe() {}
                disconnect() {}
            };
            global.setInterval = () => 0;
            const install = (%s);
            const result = install([{tagName: 'DIV'}, %s]);
            if (!result.error) {
                const listener = window.__pwListen.listeners.test;
                for (const text of %s) {
                    const node = {tagName: 'P', nodeType: 1, isConnected: true, textContent: text};
                    listener.observer.callback([{type: 'childList', addedNodes: [node], removedNodes: []}]);
                }
                result.matches = listener.queue.map(item => item.text);
            }
            console.log(JSON.stringify(result));
        """ % (listen.INSTALL_JS, json.dumps(config), json.dumps(messages))
        result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_match_global_regex_does_not_keep_state(self):
        texts = ("passed", "passed", "PASSED")
        self.assertEqual(self.run_match("/passed/g", *texts)["matches"], ["passed", "passed"])
        self.assertEqual(self.run_match("/passed/gi", *texts)["matches"], list(texts))

    def test_match_unknown_regex_flag_reports_error(self):
        result = self.run_match("/passed/x")
        self.assertIn("flag", result["error"])
        self.assertIn("x", result["error"])

    def test_match_path_remains_plain_text(self):
        # Each of these ends in letters that are partly flags.
        for path in ("/home/news", "/home/music", "/docs/guides", "/build/dist", "/home/dev"):
            with self.subTest(path=path):
                there = f"Read {path.upper()} today"
                self.assertEqual(self.run_match(path, path.split("/")[1], there)["matches"], [there])

    def test_match_says_how_to_look_for_a_short_path(self):
        self.assertIn("leave out the first /", self.run_match("/users/id", "users")["error"])
        self.assertEqual(self.run_match("users/id", "users", "/users/id")["matches"], ["/users/id"])

    def test_stays_holds_until_duration_and_resets_on_non_match(self):
        config = {"name": "status", "on": ["text"], "match": "green", "staysMs": 2000,
                  "maxQueue": 20, "maxText": 1000}
        harness = """
            let now = 1000;
            Date.now = () => now;
            global.window = {addEventListener() {}};
            global.location = {href: 'about:blank'};
            global.MutationObserver = class {
                constructor(callback) { this.callback = callback; }
                observe() {}
                disconnect() {}
            };
            global.setInterval = () => 0;
            const install = (%s);
            const result = install([{tagName: 'P', nodeType: 1, isConnected: true}, %s]);
            const listener = window.__pwListen.listeners.status;
            const place = () => ({tagName: 'P', nodeType: 1, isConnected: true, childNodes: []});
            const status = place(), clock = place();
            const emit = (node, text) => {
                node.textContent = text;
                const target = {parentElement: node, data: text};
                listener.observer.callback([{type: 'characterData', target, oldValue: ''}]);
            };
            const heard = [];
            const at = (time, act) => { now = time; if (act) act(); listener.review(); heard.push([time, listener.queue.length]); };
            at(1000, () => emit(status, 'green'));
            at(2000, () => emit(status, 'red'));
            at(2500, () => emit(status, 'green'));
            at(4000, () => emit(clock, 'checked 4 seconds ago'));
            at(4499);
            at(4500);
            at(9000, () => emit(status, 'green again'));
            console.log(JSON.stringify({
                error: result.error || null,
                heard,
                items: listener.queue.map(item => [item.text, item.since, item.at])
            }));
        """ % (listen.INSTALL_JS, json.dumps(config))
        result = subprocess.run(["node", "-e", harness], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertIsNone(data["error"])
        self.assertEqual(data["heard"], [[1000, 0], [2000, 0], [2500, 0], [4000, 0], [4499, 0], [4500, 1], [9000, 1]])
        self.assertEqual(data["items"], [["green", 2500, 4500]])

    def test_refs_map_to_aria_ref_selectors(self):
        code = listen.install_code({"name": "inbox", "target": "f1e7"})
        self.assertIn("aria-ref=", code)
        self.assertIn('"target":"f1e7"', code)


class SelfSuppressionTests(unittest.TestCase):
    def test_window_includes_grace(self):
        windows = [[10_000, 11_000]]
        self.assertTrue(listen.is_self(10_500, windows))
        self.assertTrue(listen.is_self(11_000 + listen.SELF_GRACE_MS, windows))
        self.assertFalse(listen.is_self(11_000 + listen.SELF_GRACE_MS + 1, windows))
        self.assertFalse(listen.is_self(9_000, windows))

    def test_actions_recorded_only_while_listening_and_capped(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            listen.record_action(root, "test-session", 1.0, 2.0)
            self.assertEqual(listen.load_actions(root, "test-session"), [])
            active_registry(root, "inbox")
            for second in range(30):
                listen.record_action(root, "test-session", second, second + 0.5)
            windows = listen.load_actions(root, "test-session")
            self.assertEqual(len(windows), listen.ACTION_WINDOWS)
            self.assertEqual(windows[-1], [29_000, 29_500])


    def test_only_actions_that_touched_the_page_count_and_only_from_that_moment(self):
        here, elsewhere, dialog = [10_000, 12_000], [20_000, 22_000], [30_000, 31_000, 1]
        self.assertEqual(listen.windows_on_page([here, elsewhere, dialog], [11_200, 11_900]),
                         [[11_200, 12_000], [30_000, 31_000]])
        self.assertEqual(listen.windows_on_page([here], None), [here], "a listener from an older version")

    def test_answering_a_dialog_counts_without_any_input_event(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            active_registry(root, "inbox")
            listen.record_action(root, "test-session", 1.0, 2.0, silent=True)
            listen.record_action(root, "test-session", 3.0, 4.0)
            self.assertEqual(listen.load_actions(root, "test-session"), [[1000, 2000, 1], [3000, 4000]])


class NextTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.sleep = mock.patch.object(listen.time, "sleep")
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.directory.cleanup()

    def items_reply(self, *items, pending=0):
        return {"status": "items", "listener": "inbox", "instance": "inst-inbox", "tab": 0,
                "url": "http://x/", "items": list(items), "dropped": 0, "pending": pending,
                "otherPending": 0}

    def cursor(self, name="inbox"):
        return listen.load_registry(self.root, "test-session")[name].get("cursor")

    def test_cursor_is_recorded_only_after_printing(self):
        active_registry(self.root, "inbox")
        seen = []
        real_emit = listen._emit
        def emit(payload):
            seen.append(self.cursor())
            real_emit(payload)
        item = {"seq": 7, "kind": "added", "text": "hi", "at": 1_000}
        with mock.patch.object(listen, "_emit", side_effect=emit):
            code, _, _ = run_main(["next"], FakeBridge(self.root, [self.items_reply(item)]).bridge)
        self.assertEqual(code, 0)
        self.assertEqual(seen, [None], "cursor must not move before the event is printed")
        self.assertEqual(self.cursor(), 7)

    def test_delivered_changes_are_never_repeated(self):
        active_registry(self.root, "inbox")
        registry = listen.load_registry(self.root, "test-session")
        registry["inbox"]["cursor"] = 5
        listen.save_registry(self.root, "test-session", registry)
        items = [{"seq": seq, "kind": "added", "text": f"m{seq}", "at": 1_000} for seq in (4, 5, 6)]
        code, lines, _ = run_main(["next"], FakeBridge(self.root, [self.items_reply(*items)]).bridge)
        self.assertEqual((code, lines[-1]["count"], lines[-1]["text"]), (0, 1, "m6"))

    def test_dropped_changes_are_reported_once(self):
        active_registry(self.root, "inbox")
        first = self.items_reply({"seq": 51, "kind": "added", "text": "a", "at": 1_000})
        first["dropped"] = 50
        second = self.items_reply({"seq": 52, "kind": "added", "text": "b", "at": 1_000})
        second["dropped"] = 50
        _, lines, _ = run_main(["next"], FakeBridge(self.root, [first]).bridge)
        self.assertEqual(lines[-1]["dropped"], 50)
        _, lines, _ = run_main(["next"], FakeBridge(self.root, [second]).bridge)
        self.assertEqual(lines[-1]["dropped"], 0)

    def test_dropped_changes_are_still_reported_after_a_batch_of_the_agents_own_actions(self):
        active_registry(self.root, "inbox")
        listen.record_action(self.root, "test-session", 10.0, 11.0)
        own = dict(self.items_reply({"seq": 1, "at": 10500, "kind": "added", "text": "mine"}), dropped=50)
        other = dict(self.items_reply({"seq": 2, "at": 90000, "kind": "added", "text": "theirs"}), dropped=50)
        fake = FakeBridge(self.root, [own, other])
        code, lines, _ = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual((code, lines[-1]["text"], lines[-1]["dropped"]), (0, "theirs", 50))

    def test_batch_from_a_replaced_listener_is_ignored(self):
        active_registry(self.root, "inbox")
        stale = self.items_reply({"seq": 1, "kind": "added", "text": "old instance", "at": 1_000})
        stale["instance"] = "previous"
        fresh = self.items_reply({"seq": 1, "kind": "added", "text": "current", "at": 1_000})
        code, lines, _ = run_main(["next"], FakeBridge(self.root, [stale, fresh]).bridge)
        self.assertEqual((code, lines[-1]["text"]), (0, "current"))

    def test_constant_own_activity_still_times_out(self):
        active_registry(self.root, "inbox")
        now = time.time() * 1000
        listen.record_action(self.root, "test-session", now / 1000, now / 1000 + 3600)
        own = [self.items_reply({"seq": seq, "kind": "added", "text": "mine", "at": now})
               for seq in range(1, 400)]
        fake = FakeBridge(self.root, own, default={"status": "idle"})
        with mock.patch.object(listen, "ROUND_SECONDS", 0.01):
            code, lines, _ = run_main(["next", "--timeout", "50ms"], fake.bridge)
        self.assertEqual(code, listen.EXIT_TIMEOUT)
        self.assertGreater(lines[-1]["skipped_self"], 0)

    def test_skips_own_actions_and_delivers_real_change(self):
        active_registry(self.root, "inbox")
        now = time.time() * 1000
        listen.record_action(self.root, "test-session", (now - 500) / 1000, now / 1000)
        own = {"seq": 1, "kind": "added", "text": "my reply", "tag": "li", "at": now}
        real = {"seq": 2, "kind": "added", "text": "Are you free at 6?", "tag": "li", "role": "row",
                "at": now + listen.SELF_GRACE_MS + 5_000}
        fake = FakeBridge(self.root, [{"status": "idle"}, self.items_reply(own), self.items_reply(real)])
        code, lines, _ = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual(code, 0)
        event = lines[-1]
        self.assertEqual(event["status"], "event")
        self.assertEqual(event["text"], "Are you free at 6?")
        self.assertEqual(event["role"], "row")
        self.assertEqual(event["skipped_self"], 1)
        self.assertEqual(event["count"], 1)
        self.assertNotIn("items", event)
        self.assertEqual(fake.locks, 3, "each round takes and releases the session lock")

    def test_a_message_the_page_knows_is_somebody_elses_is_delivered(self):
        active_registry(self.root, "inbox")
        now = time.time() * 1000
        listen.record_action(self.root, "test-session", (now - 500) / 1000, now / 1000)
        own = {"seq": 1, "kind": "added", "key": "1", "text": "my reply", "at": now}
        other = {"seq": 2, "kind": "added", "key": "2", "text": "one more thing", "at": now, "others": True}
        fake = FakeBridge(self.root, [dict(self.items_reply(own, other), hands=[now - 100])])
        code, lines, _ = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual((code, lines[-1]["text"], lines[-1]["count"], lines[-1]["skipped_self"]),
                         (0, "one more thing", 1, 1))
        self.assertNotIn("others", lines[-1])

    def test_include_self_delivers_everything(self):
        active_registry(self.root, "inbox")
        now = time.time() * 1000
        listen.record_action(self.root, "test-session", now / 1000, now / 1000)
        own = {"seq": 1, "kind": "added", "text": "mine", "at": now}
        fake = FakeBridge(self.root, [self.items_reply(own)])
        code, lines, _ = run_main(["next", "--include-self"], fake.bridge)
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1]["text"], "mine")

    def test_batches_carry_items(self):
        active_registry(self.root, "inbox")
        items = [{"seq": i, "kind": "added", "text": f"m{i}", "at": 1_000 + i} for i in (1, 2, 3)]
        fake = FakeBridge(self.root, [self.items_reply(*items, pending=4)])
        code, lines, _ = run_main(["next"], fake.bridge)
        event = lines[-1]
        self.assertEqual((code, event["count"], event["seq"], event["pending"]), (0, 3, 3, 4))
        self.assertEqual([item["text"] for item in event["items"]], ["m1", "m2", "m3"])

    def test_keyed_items_carry_their_key(self):
        active_registry(self.root, "inbox")
        items = [{"seq": i, "kind": "added", "key": f"id-{i}", "text": f"m{i}", "at": 1_000 + i} for i in (1, 2)]
        fake = FakeBridge(self.root, [self.items_reply(*items)])
        code, lines, _ = run_main(["next"], fake.bridge)
        event = lines[-1]
        self.assertEqual((code, event["key"]), (0, "id-1"))
        self.assertEqual([item["key"] for item in event["items"]], ["id-1", "id-2"])

    def test_a_failed_last_look_is_repeated_before_saying_nothing_happened(self):
        active_registry(self.root, "inbox")
        item = {"seq": 1, "kind": "added", "text": "just in time", "at": 1_000}

        def until_the_time_is_over(_calls):
            end = time.monotonic() + 0.002
            while time.monotonic() < end:
                pass
        fake = FakeBridge(self.root, [self.failure("busy"), self.items_reply(item)], after_call=until_the_time_is_over)
        code, lines, _ = run_main(["next", "--timeout", "1ms"], fake.bridge)
        self.assertEqual((code, lines[-1].get("text")), (0, "just in time"))

    def test_timeout_exits_124(self):
        active_registry(self.root, "inbox")
        fake = FakeBridge(self.root, [], default={"status": "idle"})
        with mock.patch.object(listen, "ROUND_SECONDS", 0.01):
            code, lines, _ = run_main(["next", "inbox", "--timeout", "10ms"], fake.bridge)
        self.assertEqual(code, listen.EXIT_TIMEOUT)
        self.assertEqual(lines[-1]["status"], "timeout")

    def test_lost_listener_exits_3_and_is_remembered(self):
        active_registry(self.root, "inbox")
        fake = FakeBridge(self.root, [{"status": "lost", "lost": [{"name": "inbox", "reason": "page_changed"}]}])
        code, lines, _ = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual(code, listen.EXIT_LOST)
        self.assertEqual((lines[-1]["status"], lines[-1]["reason"]), ("lost", "page_changed"))
        self.assertIn("pw listen start", lines[-1]["hint"])
        entry = listen.load_registry(self.root, "test-session")["inbox"]
        self.assertEqual((entry["state"], entry["lost_reason"]), ("lost", "page_changed"))
        code, _, error = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("was lost (page_changed)", error)

    def test_removed_target_is_reported_with_its_reason(self):
        active_registry(self.root, "inbox", "status")
        fake = FakeBridge(self.root, [{"status": "lost", "lost": [
            {"name": "inbox", "reason": "target_removed"}, {"name": "status", "reason": "page_changed"}]}])
        code, lines, _ = run_main(["next"], fake.bridge)
        event = lines[-1]
        self.assertEqual((code, event["listener"], event["reason"]), (listen.EXIT_LOST, "inbox", "target_removed"))
        self.assertEqual([item["reason"] for item in event["lost"]], ["target_removed", "page_changed"])

    def test_stopping_a_listener_ends_a_waiting_next(self):
        active_registry(self.root, "inbox")
        stop = lambda calls: listen.save_registry(self.root, "test-session", {}) if calls == 1 else None
        fake = FakeBridge(self.root, [{"status": "idle"}], after_call=stop)
        code, lines, _ = run_main(["next", "inbox"], fake.bridge)
        self.assertEqual((code, lines[-1]["reason"]), (listen.EXIT_LOST, "stopped"))

    def test_no_listeners_is_a_clear_error(self):
        fake = FakeBridge(self.root, [])
        code, _, error = run_main(["next"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("pw listen start", error)

    def failure(self, message="Execution context was destroyed"):
        return SimpleNamespace(returncode=1, stdout="", stderr=message)

    def test_one_failed_round_is_retried(self):
        active_registry(self.root, "inbox")
        real = {"seq": 1, "kind": "added", "text": "hello", "at": 1_000}
        fake = FakeBridge(self.root, [self.failure(), self.items_reply(real)])
        code, lines, _ = run_main(["next"], fake.bridge)
        self.assertEqual((code, lines[-1]["text"]), (0, "hello"))

    def test_repeated_failures_give_up(self):
        active_registry(self.root, "inbox")
        fake = FakeBridge(self.root, [self.failure("boom")] * listen.RUN_CODE_ATTEMPTS)
        code, _, error = run_main(["next"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("boom", error)

    def test_closed_browser_stops_waiting_at_once(self):
        active_registry(self.root, "inbox")
        fake = FakeBridge(self.root, [self.failure("Target page, context or browser has been closed")],
                          open_answers=[True, False])
        code, _, error = run_main(["next"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("closed while waiting", error)
        self.assertEqual(len(fake.codes), 1)

    def test_reattached_count_is_reported(self):
        active_registry(self.root, "inbox")
        reply = self.items_reply({"seq": 4, "kind": "added", "text": "after swap", "at": 1_000})
        reply["reattached"] = 2
        code, lines, _ = run_main(["next"], FakeBridge(self.root, [reply]).bridge)
        self.assertEqual((code, lines[-1]["reattached"]), (0, 2))


class LiveListenersTests(unittest.TestCase):
    """`pw open` and `pw goto` ask this before they leave a page."""

    def ask(self, reply, any_tab=False, **options):
        with tempfile.TemporaryDirectory() as directory:
            active_registry(Path(directory), "inbox", "status")
            return listen.live_listeners(FakeBridge(Path(directory), [reply], **options).bridge, any_tab)

    def test_only_the_ones_that_work_count(self):
        found = [{"name": "inbox", "instance": "inst-inbox", "tab": 0, "health": "ok"},
                 {"name": "status", "instance": "from-another-time", "tab": 0, "health": "ok"}]
        reply = {"status": "ok", "current": 0, "listeners": found}
        self.assertEqual(self.ask(reply), ["inbox"])
        self.assertEqual(self.ask(dict(reply, current=1)), [], "it listens in another tab")
        self.assertEqual(self.ask(dict(reply, current=1), any_tab=True), ["inbox"])
        self.assertEqual(self.ask(dict(reply, listeners=[dict(found[0], health="lost")])), [])

    def test_a_page_that_cannot_be_asked_keeps_them(self):
        both = ["inbox", "status"]
        self.assertEqual(self.ask({"status": "ok", "current": 0, "listeners": [], "unsure": True}), both)
        failed = SimpleNamespace(returncode=1, stdout="", stderr="busy")
        self.assertEqual(self.ask(failed), both)
        self.assertEqual(self.ask(failed, open_answers=[False]), [], "a closed browser listens to nothing")


class ReplyParsingTests(unittest.TestCase):
    def test_notices_before_the_json_are_ignored(self):
        self.assertEqual(listen.parse_reply('notice: upgraded\n{"status": "idle"}\n'), {"status": "idle"})

    def test_non_objects_are_rejected(self):
        for text in ("", "[]", "### Error\nboom", "null"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                listen.parse_reply(text)


class StartListStopTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_start_registers_and_reports(self):
        fake = FakeBridge(self.root, [{"status": "listening", "tab": 0, "url": "http://x/",
                                       "target": {"tag": "ul"}, "replaced": False}])
        code, lines, _ = run_main(["start", "e12", "--name", "inbox", "--match", "free"], fake.bridge)
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1]["listener"], "inbox")
        self.assertEqual(lines[-1]["status"], "listening")
        entry = listen.load_registry(self.root, "test-session")["inbox"]
        self.assertEqual((entry["state"], entry["target"], entry["match"]), ("active", "e12", "free"))
        self.assertIn('"match":"free"', fake.codes[0])
        self.assertIn('"ref":true', fake.codes[0])

    def test_css_targets_are_not_refs(self):
        fake = FakeBridge(self.root, [{"status": "listening", "tab": 0, "url": "http://x/",
                                       "target": {"tag": "ul"}, "follows": True}])
        code, lines, _ = run_main(["start", "#messages"], fake.bridge)
        self.assertEqual((code, lines[-1]["follows_replacement"]), (0, True))
        self.assertIn('"ref":false', fake.codes[0])

    def test_start_error_is_not_registered(self):
        fake = FakeBridge(self.root, [{"status": "error", "error": "target not found"}])
        code, _, error = run_main(["start", "e99"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("target not found", error)
        self.assertEqual(listen.load_registry(self.root, "test-session"), {})

    def test_attributes_require_attr_kind(self):
        fake = FakeBridge(self.root, [])
        code, _, error = run_main(["start", "--attributes", "class"], fake.bridge)
        self.assertEqual(code, listen.EXIT_ERROR)
        self.assertIn("--on attr", error)

    def test_key_listener_is_registered_without_removals(self):
        fake = FakeBridge(self.root, [{"status": "listening", "tab": 0, "url": "http://x/",
                                       "target": {"tag": "div"}, "follows": True, "known": 41}])
        code, lines, _ = run_main(["start", "#chat", "--name", "chat", "--on", "any",
                                   "--key", "data-id", "--new-at", "end"], fake.bridge)
        self.assertEqual(code, 0)
        reply = lines[-1]
        self.assertEqual((reply["key"], reply["new_at"], reply["known"]), ("data-id", "end", 41))
        self.assertEqual(reply["on"], ["added", "text", "attr"])
        self.assertIn('"key":"data-id"', fake.codes[0])
        self.assertIn('"newAt":"end"', fake.codes[0])
        self.assertIn('"on":["added","text","attr"]', fake.codes[0])
        entry = listen.load_registry(self.root, "test-session")["chat"]
        self.assertEqual((entry["key"], entry["new_at"], entry["on"]), ("data-id", "end", ["added", "text", "attr"]))

    def test_key_options_are_checked_before_touching_the_page(self):
        for args, message in ((["--new-at", "end"], "only applies with --key"),
                              (["--key", "data-id", "--on", "text"], "must include added")):
            fake = FakeBridge(self.root, [])
            code, _, error = run_main(["start", *args], fake.bridge)
            self.assertEqual((code, fake.codes), (listen.EXIT_ERROR, []))
            self.assertIn(message, error)

    def test_plain_listener_output_is_unchanged(self):
        fake = FakeBridge(self.root, [{"status": "listening", "tab": 0, "url": "http://x/",
                                       "target": {"tag": "ul"}, "known": 0}])
        code, lines, _ = run_main(["start", "#messages"], fake.bridge)
        self.assertEqual(code, 0)
        self.assertFalse({"key", "new_at", "known"} & set(lines[-1]))

    def test_list_marks_missing_listeners_lost(self):
        active_registry(self.root, "inbox", "status")
        live = {"name": "inbox", "instance": "inst-inbox", "pending": 2, "dropped": 0, "url": "http://x/", "tab": 0}
        fake = FakeBridge(self.root, [{"status": "ok", "unsure": False, "listeners": [live]}])
        code, lines, _ = run_main(["list"], fake.bridge)
        rows = {row["listener"]: row for row in lines[-1]["listeners"]}
        self.assertEqual(code, 0)
        self.assertEqual((rows["inbox"]["state"], rows["inbox"]["pending"]), ("active", 2))
        self.assertEqual(rows["status"]["state"], "lost")

    def test_list_keeps_a_listener_whose_element_is_gone_until_its_changes_were_read(self):
        active_registry(self.root, "inbox")
        gone = {"name": "inbox", "instance": "inst-inbox", "dropped": 0, "url": "http://x/", "tab": 0, "health": "lost"}
        for pending, state in ((2, "active"), (0, "lost")):
            fake = FakeBridge(self.root, [{"status": "ok", "unsure": False, "listeners": [dict(gone, pending=pending)]}])
            _, lines, _ = run_main(["list"], fake.bridge)
            row = lines[-1]["listeners"][0]
            self.assertEqual((row["state"], row["health"], row["pending"]), (state, "lost", pending))
            self.assertEqual(listen.load_registry(self.root, "test-session")["inbox"]["state"], state)

    def test_a_listener_with_unread_changes_still_guards_its_page(self):
        active_registry(self.root, "inbox")
        gone = {"name": "inbox", "instance": "inst-inbox", "tab": 0, "health": "lost"}
        for pending, names in ((1, ["inbox"]), (0, [])):
            fake = FakeBridge(self.root, [{"status": "ok", "unsure": False, "current": 0,
                                           "listeners": [dict(gone, pending=pending)]}])
            self.assertEqual(listen.live_listeners(fake.bridge, any_tab=False), names)

    def test_stop_all_clears_state(self):
        active_registry(self.root, "inbox")
        listen.record_action(self.root, "test-session", 1.0, 2.0)
        fake = FakeBridge(self.root, [{"status": "stopped", "stopped": ["inbox"]}])
        code, lines, _ = run_main(["stop", "--all"], fake.bridge)
        self.assertEqual((code, lines[-1]["listeners"]), (0, ["inbox"]))
        self.assertEqual(listen.load_registry(self.root, "test-session"), {})
        self.assertEqual(listen.load_actions(self.root, "test-session"), [])


class AdapterRoutingTests(unittest.TestCase):
    def test_listen_routes_without_holding_the_session_lock(self):
        with mock.patch.object(pw.listen, "main", return_value=0) as routed, \
                mock.patch.object(pw, "command_lock") as lock, \
                mock.patch.object(pw, "prepared_environment", side_effect=lambda env: dict(env)), \
                mock.patch.object(pw.diagnostics, "configure"):
            code = pw._main(["--session=listen-test", "listen", "next", "inbox"])
        self.assertEqual(code, 0)
        args, bridge = routed.call_args.args
        self.assertEqual(args, ["next", "inbox"])
        self.assertEqual(bridge.session, "listen-test")
        lock.assert_not_called()

    def test_only_interactions_record_action_windows(self):
        with mock.patch.object(pw.listen, "record_action") as record:
            with pw._action_window("s", "snapshot"):
                pass
            record.assert_not_called()
            with pw._action_window("s", "click"):
                pass
            record.assert_called_once()


if __name__ == "__main__":
    unittest.main()
