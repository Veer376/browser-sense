"""Opt-in live regression suite for `pw listen`; never touches the personal Chrome profile.

Run with `python3 scripts/e2e.py listen`. Each class uses its own temporary HOME (adapter
state and listener registry), socket directory, output directory and standalone
headless browser session, and serves local fixtures from 127.0.0.1.
"""

from __future__ import annotations

import datetime as dt
import functools
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import support

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "skills/browser-sense/scripts/pw.py"
FIXTURES = ROOT / "tests/fixtures"
E2E = os.environ.get("BROWSER_SENSE_E2E") == "1"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def end_headers(self):
        if self.path.endswith("?sandboxed"):
            self.send_header("Content-Security-Policy", "sandbox allow-scripts")
        super().end_headers()


class LiveSession:
    """One isolated standalone browser session driven through the real adapter."""

    def __init__(self, prefix: str):
        self.scratch = support.Scratch(prefix, os.environ.get("BROWSER_SENSE_E2E_SCRATCH"))
        self.sockets = support.sockets()
        support.playwright_cli()
        root = Path(self.scratch.name)
        home = root / "home"
        home.mkdir()
        self.output = root / "captures"
        self.cwd = root
        env = support.as_a_person(dict(os.environ))
        for key in ("LOCAL_SYSTEM_CONVERSATION_ID", "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                    "CLAUDE_CODE_SESSION_ID", "PLAYWRIGHT_CLI_SESSION", "PLAYWRIGHT_MCP_EXTENSION_TOKEN",
                    "PLAYWRIGHT_MCP_EXTENSION_TOKEN_FILE"):
            env.pop(key, None)
        env.update({
            **support.home(home),
            "PWTEST_SOCKETS_DIR": self.sockets.name,
            "PW_OUTPUT_DIR": str(self.output),
            "PW_BROWSER_MODE": "standalone",
            "PW_ACTION_VISUALS": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        self.env = env
        self.home = home
        self.session = prefix + uuid4().hex[:8]
        handler = functools.partial(QuietHandler, directory=str(FIXTURES))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.opened = False

    def command(self, *args: str) -> list[str]:
        return [sys.executable, str(ADAPTER), f"--session={self.session}", *args]

    def run(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
        return subprocess.run(self.command(*args), env=self.env, encoding="utf-8", cwd=self.cwd,
                              capture_output=True, timeout=timeout, check=False)

    def spawn(self, *args: str) -> subprocess.Popen[str]:
        return subprocess.Popen(self.command(*args), env=self.env, encoding="utf-8", cwd=self.cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def close(self) -> None:
        try:
            if self.opened:
                self.run("close", timeout=60)
        finally:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join(timeout=5)
            self.sockets.cleanup()
            self.scratch.cleanup()


def last_json(text: str) -> dict | None:
    for line in reversed(text.strip().splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return None


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class ListenE2E(unittest.TestCase):
    live: LiveSession

    @classmethod
    def setUpClass(cls):
        cls.live = LiveSession("bs-listen-")
        result = cls.live.run("open", cls.live.base + "/listen-chat.html")
        if result.returncode != 0:
            cls.live.close()
            raise RuntimeError("could not open the fixture: " + result.stderr[-800:])
        cls.live.opened = True

    @classmethod
    def tearDownClass(cls):
        cls.live.close()

    def setUp(self):
        self.listen("stop", "--all")
        self.ok("goto", self.live.base + "/listen-chat.html")

    # -- helpers -----------------------------------------------------------

    def ok(self, *args: str, timeout: float = 120) -> str:
        result = self.live.run(*args, timeout=timeout)
        self.assertEqual(result.returncode, 0, f"{args[:2]}: {result.stderr[-800:]}")
        return result.stdout

    def page(self, script: str) -> str:
        return self.ok("eval", script)

    def listen(self, *args: str, timeout: float = 120) -> tuple[int, dict | None, str]:
        result = self.live.run("listen", *args, timeout=timeout)
        return result.returncode, last_json(result.stdout), result.stderr

    def start(self, *args: str) -> dict:
        code, payload, error = self.listen("start", *args)
        self.assertEqual(code, 0, error[-800:])
        self.assertEqual(payload["status"], "listening")
        return payload

    def next(self, *args: str, timeout: str = "10s") -> tuple[int, dict]:
        code, payload, error = self.listen("next", *args, "--timeout", timeout)
        self.assertIsNotNone(payload, error[-800:])
        return code, payload

    def finish(self, process: subprocess.Popen[str], timeout: float = 60) -> tuple[int, dict | None, str]:
        stdout, stderr = process.communicate(timeout=timeout)
        return process.returncode, last_json(stdout), stderr

    # -- delivery ----------------------------------------------------------

    def test_added_message_is_delivered_with_context(self):
        self.start("#messages", "--name", "inbox", "--on", "added")
        self.page("() => window.incoming('Are you free at 6?')")
        code, event = self.next("inbox")
        self.assertEqual(code, 0, event)
        self.assertEqual((event["status"], event["kind"], event["tag"], event["role"]),
                         ("event", "added", "li", "row"))
        self.assertTrue(event["text"].startswith("Are you free at 6?"))
        self.assertEqual((event["count"], event["pending"], event["dropped"]), (1, 0, 0))

    def test_burst_is_batched_by_debounce(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "600ms")
        self.page("() => window.burst(['one', 'two', 'three'])")
        code, event = self.next("inbox")
        self.assertEqual((code, event["count"]), (0, 3))
        self.assertEqual([item["text"].split()[0] for item in event["items"]], ["one", "two", "three"])

    def test_changes_queue_while_nobody_waits(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.page("() => window.incoming('first')")
        self.page("() => window.incoming('second')")
        code, listing, _ = self.listen("list")
        self.assertEqual((code, listing["listeners"][0]["pending"]), (0, 2))
        code, event = self.next("inbox")
        self.assertEqual((code, event["count"]), (0, 2))

    def test_any_listener_and_pending_from_others(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.start("#status", "--name", "status", "--on", "text", "--debounce", "0")
        self.page("() => { window.typing(true); window.incoming('hi'); return true; }")
        code, first = self.next()
        self.assertEqual((code, first["pending"]), (0, 1))
        code, second = self.next()
        self.assertEqual(code, 0)
        self.assertEqual({first["listener"], second["listener"]}, {"inbox", "status"})

    def test_unicode_and_long_text_are_clipped(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.page("() => window.incoming('नमस्ते 👋 ' + 'x'.repeat(600))")
        code, event = self.next("inbox")
        self.assertEqual(code, 0)
        self.assertTrue(event["text"].startswith("नमस्ते 👋"))
        self.assertLessEqual(len(event["text"]), 300)
        self.assertTrue(event["text"].endswith("…"))

    def test_queue_overflow_reports_dropped_and_pending(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.page("() => window.flood(250)")
        code, event = self.next("inbox")
        self.assertEqual(code, 0)
        self.assertEqual((event["count"], event["dropped"], event["pending"]), (50, 50, 150))
        self.assertEqual(event["text"].split()[:2], ["flood", "50"])

    # -- noise suppression -------------------------------------------------

    def test_rerender_and_unchanged_text_do_not_wake(self):
        self.page("() => { window.incoming('a'); window.incoming('b'); window.typing(true); return true; }")
        self.start("#messages", "--name", "inbox", "--on", "added")
        self.start("#status", "--name", "status", "--on", "text", "--debounce", "0")
        self.page("() => { window.rerender(); window.typing(true); return true; }")
        code, event = self.next(timeout="3s")
        self.assertEqual((code, event["status"]), (124, "timeout"))

    def test_own_interactions_are_skipped_but_can_be_included(self):
        self.start("#messages", "--name", "inbox", "--on", "added")
        self.ok("replace", "#draft", "my own reply", "--submit")
        code, event = self.next("inbox", timeout="3s")
        self.assertEqual((code, event["status"]), (124, "timeout"))
        self.assertGreaterEqual(event["skipped_self"], 1)
        self.ok("replace", "#draft", "visible to include-self", "--submit")
        code, event = self.next("inbox", "--include-self", timeout="5s")
        self.assertEqual(code, 0)
        self.assertTrue(event["text"].startswith("visible to include-self"))

    def test_match_filters_substring_and_regex(self):
        self.start("#messages", "--name", "urgent", "--on", "added", "--match", "urgent", "--debounce", "0")
        self.start("#messages", "--name", "calls", "--on", "added", "--match", "/^call me/i", "--debounce", "0")
        self.page("() => window.incoming('hello there')")
        code, event = self.next(timeout="3s")
        self.assertEqual(code, 124)
        self.page("() => window.incoming('URGENT: server down')")
        code, event = self.next("urgent")
        self.assertEqual((code, event["listener"]), (0, "urgent"))
        self.page("() => window.incoming('Call me when free')")
        code, event = self.next("calls")
        self.assertEqual((code, event["listener"]), (0, "calls"))

    def test_match_global_regex_matches_repeated_text(self):
        self.start("#messages", "--name", "global", "--on", "added", "--match", "/passed/g", "--debounce", "0")
        self.start("#messages", "--name", "global-i", "--on", "added", "--match", "/passed/gi", "--debounce", "0")
        for _ in range(2):
            self.page("() => window.incoming('passed')")
            self.assertEqual(self.next("global", timeout="3s")[0], 0)
            self.assertEqual(self.next("global-i", timeout="3s")[0], 0)
        self.page("() => window.incoming('PASSED')")
        self.assertEqual(self.next("global-i", timeout="3s")[0], 0)
        self.assertEqual(self.next("global", timeout="2s")[0], 124)

    def test_match_unknown_regex_flag(self):
        code, _, error = self.listen("start", "#messages", "--match", "/passed/x")
        self.assertNotEqual(code, 0)
        self.assertIn("flag", error)
        self.assertIn("x", error)

    def test_match_path_is_plain_text(self):
        self.start("#messages", "--name", "path", "--on", "added", "--match", "/home/news", "--debounce", "0")
        self.page("() => window.incoming('Read /HOME/NEWS today')")
        self.assertEqual(self.next("path", timeout="3s")[0], 0)

    def test_reload_wakes_when_text_changes_on_third_visit(self):
        visits = {"count": 0}
        class ReloadHandler(QuietHandler):
            def do_GET(self):
                if self.path == "/reload-check.html":
                    visits["count"] += 1
                    body = "ready" if visits["count"] >= 3 else "pending"
                    html = f"<!doctype html><html><body><p id='order'>{body}</p></body></html>".encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                    return
                super().do_GET()

        server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(ReloadHandler, directory=str(FIXTURES)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        prev = self.live.env.get("PW_LISTEN_MIN_RELOAD_SECONDS")
        self.live.env["PW_LISTEN_MIN_RELOAD_SECONDS"] = "0.5"
        try:
            url = f"http://127.0.0.1:{server.server_port}/reload-check.html"
            self.ok("goto", url)
            self.start("#order", "--name", "order", "--reload", "1s")
            code, event = self.next("order", timeout="8s")
            self.assertEqual((code, event["kind"], event["text"], event["before"]), (0, "reload", "ready", "pending"))
            self.assertGreaterEqual(visits["count"], 3)
        finally:
            if prev is None:
                self.live.env.pop("PW_LISTEN_MIN_RELOAD_SECONDS", None)
            else:
                self.live.env["PW_LISTEN_MIN_RELOAD_SECONDS"] = prev
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    # -- --stays -----------------------------------------------------------
    # The page itself plays each story with timers and writes down when it did what. So a slow computer
    # makes these tests slower, but never wrong.

    def play(self, *steps: tuple[int, str, str]) -> None:
        """Each step: after how many milliseconds, a name for that moment, and what the page does then."""
        acts = ",".join(f"[{after}, {json.dumps(name)}, () => {{ {act} }}]" for after, name, act in steps)
        self.page(f"() => {{ window.when = {{}}; for (const [after, name, act] of [{acts}]) "
                  "setTimeout(() => { act(); when[name] = Date.now(); }, after); return true; }")

    def waited(self, event: dict, name: str) -> float:
        """How many seconds after that moment the listener spoke up."""
        spoke = dt.datetime.fromisoformat(event["at"].replace("Z", "+00:00")).timestamp()
        return spoke - json.loads(self.ok("--raw", "eval", f"() => when[{json.dumps(name)}]")) / 1000

    def stays(self, target: str, name: str, *args: str, stays: str = "2s") -> None:
        self.start(target, "--name", name, "--match", "green", "--stays", stays, "--debounce", "0", *args)

    def news(self, name: str, count: int) -> list[dict]:
        """The next changes, one by one. A slow computer gets several of them in one delivery."""
        found: list[dict] = []
        while len(found) < count:
            code, event = self.next(name)
            self.assertEqual((code, event["status"]), (0, "event"), (found, event))
            found += event.get("items") or [event]
        self.assertEqual(len(found), count, found)
        return found

    def silent(self, name: str, timeout: str = "3.5s") -> None:
        code, event = self.next(name, timeout=timeout)
        self.assertEqual((code, event["status"]), (124, "timeout"), event)

    def test_stays_starts_the_count_again_after_a_break(self):
        self.stays("#status", "status")
        self.play((0, "first", "setStatus('green')"), (1200, "red", "setStatus('red')"), (1700, "second", "setStatus('green')"))
        code, event = self.next("status")
        self.assertEqual((code, event["kind"], event["text"], event["count"]), (0, "text", "green", 1))
        self.assertGreaterEqual(self.waited(event, "second"), 1.99)
        self.assertLess(event["since"], event["at"])
        self.silent("status")  # it is still green, and that was said already
        self.play((0, "red", "setStatus('red')"), (300, "third", "setStatus('green')"))
        code, event = self.next("status")
        self.assertEqual((code, event["text"]), (0, "green"))
        self.assertGreaterEqual(self.waited(event, "third"), 1.99)

    def test_stays_is_not_disturbed_by_what_happens_around_it(self):
        self.page("""() => { document.body.insertAdjacentHTML('beforeend',
            '<div id=ticks><b>red</b> <i></i></div><div id=redrawn></div><div id=swapped><b>red</b></div>'); return true; }""")
        for name in ("ticks", "redrawn", "swapped"):
            self.stays(f"#{name}", name)
        self.play((0, "green", """
            let n = 0;
            ticks.firstElementChild.textContent = document.querySelector('#swapped b').textContent = 'green';
            setInterval(() => {
              n += 1;
              ticks.lastElementChild.textContent = `checked ${n} times`;
              redrawn.innerHTML = `<p><b>green</b> <i>checked ${n} times</i></p>`;
              document.getElementById('swapped').outerHTML = '<div id=swapped><b>green</b></div>';
            }, 150)"""))
        for name in ("ticks", "redrawn", "swapped"):
            code, event = self.next(name)
            self.assertEqual(code, 0, (name, event))
            self.assertTrue(event["text"].startswith("green"), event)
            self.assertGreaterEqual(self.waited(event, "green"), 1.99, name)

    def test_stays_says_nothing_about_what_is_gone(self):
        self.page("""() => { document.body.insertAdjacentHTML('beforeend',
            '<div id=emptied></div><div id=turned></div><div id=hiddenbox><b>red</b></div>'); return true; }""")
        for name in ("emptied", "turned", "hiddenbox"):
            self.stays(f"#{name}", name)
        self.play(
            (0, "green", "emptied.innerHTML = turned.innerHTML = '<b>green</b>'; hiddenbox.firstElementChild.textContent = 'green'"),
            (900, "gone", """emptied.firstElementChild.remove();
                turned.outerHTML = '<div id=turned><b>red</b></div>';
                hiddenbox.remove()"""))
        time.sleep(4)
        for name in ("emptied", "turned"):
            self.silent(name, "1s")
        code, event = self.next("hiddenbox", timeout="1s")
        self.assertNotEqual(event["status"], "event", event)

    def test_stays_counts_for_each_place_by_itself(self):
        self.page("""() => { document.body.insertAdjacentHTML('beforeend',
            '<ul id=builds><li>one: red</li><li>two: red</li><li>three: red</li></ul>'); return true; }""")
        self.stays("#builds", "builds")
        self.play((0, "one", "builds.children[0].firstChild.data = 'one: green'; builds.children[2].firstChild.data = 'three: green'"),
                  (900, "three", "builds.children[2].firstChild.data = 'three: red'"),
                  (1500, "two", "builds.children[1].firstChild.data = 'two: green'"))
        one, two = self.news("builds", 2)
        self.assertEqual((one["text"], two["text"]), ("one: green", "two: green"))
        self.assertGreaterEqual(self.waited(one, "one"), 1.99)
        self.assertGreaterEqual(self.waited(two, "two"), 1.99)
        self.silent("builds")

    def test_stays_follows_rows_and_attributes(self):
        self.page("""() => { document.body.insertAdjacentHTML('beforeend',
            '<ul id=jobs><li data-id=a>a <b>red</b></li><li data-id=b>b <b>red</b></li></ul><div id=away><b>red</b></div>'); return true; }""")
        self.stays("#jobs", "jobs", "--key", "data-id")
        self.stays("#status", "state", "--on", "attr", "--attributes", "data-state")
        self.stays("#away", "away")
        self.play(
            (0, "start", """jobs.children[0].lastChild.textContent = jobs.children[1].lastChild.textContent = 'green';
                setState('green'); away.firstChild.textContent = 'green'"""),
            (600, "gone", "window.row = jobs.children[0]; row.remove(); window.box = document.getElementById('away'); box.remove()"),
            (1000, "back", "jobs.append(row.cloneNode(true)); document.body.append(box.cloneNode(true)); setState('green')"))
        first, second = self.news("jobs", 2)
        self.assertEqual((first["key"], second["key"]), ("b", "a"))
        self.assertGreaterEqual(self.waited(first, "start"), 1.99)
        self.assertGreaterEqual(self.waited(second, "back"), 1.99)
        code, event = self.next("state")
        self.assertEqual((code, event["attr"], event["after"]), (0, "data-state", "green"), event)
        self.assertGreaterEqual(self.waited(event, "start"), 1.99)
        code, event = self.next("away")
        self.assertEqual((code, event["text"]), (0, "green"), event)
        self.assertGreaterEqual(self.waited(event, "back"), 1.99)

    def test_stays_also_tells_what_the_agent_did_itself(self):
        """Its own click is no news at once. That the page stayed that way is."""
        self.page("""() => { document.body.insertAdjacentHTML('beforeend', '<button id=deploy>Deploy</button>');
            deploy.onclick = () => setStatus('green'); return true; }""")
        self.stays("#status", "status", stays="400ms")
        self.ok("click", "#deploy")
        code, event = self.next("status")
        self.assertEqual((code, event["text"]), (0, "green"), event)

    def test_text_changes_report_before(self):
        self.start("#status", "--name", "status", "--on", "text", "--debounce", "0")
        self.page("() => window.setStatus('typing…')")
        code, first = self.next("status")
        self.assertEqual((code, first["kind"], first["text"]), (0, "text", "typing…"))
        self.page("() => window.setStatus('online')")
        code, second = self.next("status")
        self.assertEqual((code, second["text"], second["before"]), (0, "online", "typing…"))

    def test_removed_nodes(self):
        self.page("() => window.incoming('to be deleted')")
        self.start("#messages", "--name", "gone", "--on", "removed", "--debounce", "0")
        self.page("() => window.removeFirst()")
        code, event = self.next("gone")
        self.assertEqual((code, event["kind"]), (0, "removed"))
        self.assertTrue(event["text"].startswith("to be deleted"))

    def test_attribute_filter(self):
        self.start("#status", "--name", "state", "--on", "attr", "--attributes", "data-state", "--debounce", "0")
        self.page("() => window.setState('away')")
        code, event = self.next("state")
        self.assertEqual(code, 0)
        self.assertEqual((event["kind"], event["attr"], event["before"], event["after"], event["count"]),
                         ("attr", "data-state", "online", "away", 1))

    def test_restart_with_same_name_replaces_without_duplicates(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        again = self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "300ms")
        self.assertTrue(again["replaced"])
        self.page("() => window.incoming('once')")
        code, event = self.next("inbox")
        self.assertEqual((code, event["count"]), (0, 1))

    # -- keyed lists (virtualised chats such as WhatsApp Web) ----------------

    def keyed(self, name: str, *extra: str) -> dict:
        return self.start("#messages", "--name", name, "--on", "added", "--key", "data-id", *extra)

    def test_key_ignores_rows_the_page_adds_back_and_dividers(self):
        self.page("() => { ['old one', 'old two', 'old three'].forEach(t => window.incoming(t)); return true; }")
        started = self.keyed("chat", "--debounce", "0")
        self.assertEqual((started["key"], started["known"]), ("data-id", 3))
        self.start("#messages", "--name", "plain", "--on", "added", "--debounce", "0")
        self.page("() => { window.recycle(2); window.divider(); return true; }")
        # The same page noise wakes a listener without --key: that is the bug being fixed.
        code, noisy = self.next("plain")
        self.assertEqual(code, 0, noisy)
        code, event = self.next("chat", timeout="3s")
        self.assertEqual((code, event["status"]), (124, "timeout"))
        self.page("() => window.incoming('real news')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("real news"))
        self.assertEqual(event["count"], 1)
        self.assertRegex(event["key"], r"^msg-\d+$")

    def test_key_new_at_end_skips_older_history(self):
        self.page("() => { window.incoming('a'); window.incoming('b'); return true; }")
        self.keyed("chat", "--new-at", "end", "--debounce", "0")
        self.keyed("anywhere", "--debounce", "0")
        self.page("() => window.loadOlder(['older x', 'older y'])")
        code, event = self.next("chat", timeout="3s")
        self.assertEqual(code, 124, event)
        code, event = self.next("anywhere")
        self.assertEqual((code, event["count"]), (0, 2))
        self.page("() => window.incoming('newest')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("newest"))

    def test_key_counts_a_reply_quoting_an_old_message_once(self):
        self.page("() => { window.incoming('original'); window.incoming('other'); return true; }")
        self.keyed("chat", "--new-at", "end", "--debounce", "0")
        self.page("() => window.incomingQuote('replying to you')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertEqual(event["count"], 1, event)
        self.assertIn("replying to you", event["text"])

    def test_key_remembers_own_messages(self):
        self.page("() => window.incoming('hello')")
        self.keyed("chat")
        self.ok("replace", "#draft", "my reply", "--submit")
        code, event = self.next("chat", timeout="3s")
        self.assertEqual((code, event["status"]), (124, "timeout"))
        self.assertGreaterEqual(event["skipped_self"], 1)
        time.sleep(2)  # Past the self-suppression window: only the remembered id keeps this quiet.
        self.page("() => window.recycle(5)")
        code, event = self.next("chat", timeout="3s")
        self.assertEqual(code, 124, event)

    def test_messages_written_while_the_agent_answers_are_not_mistaken_for_its_own(self):
        self.answer_while_they_write("On it, one moment.")

    def test_messages_written_while_the_agent_types_a_long_answer_are_not_lost(self):
        self.answer_while_they_write("On it, one moment. I will look at every step of it and tell you what I find. " * 6)

    def answer_while_they_write(self, answer: str) -> None:
        self.page("() => window.incoming('Open my site')")
        self.keyed("chat", "--new-at", "end", "--debounce", "1s")
        self.page("() => window.interrupt('the checkout page', 'on a phone please')")
        self.ok("replace", "#draft", answer, "--submit")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        texts = [item["text"].split(" 10:42")[0] for item in event.get("items", [event])]
        self.assertEqual(texts, ["the checkout page", "on a phone please"])
        self.assertEqual(event["skipped_self"], 1, "its own answer stays quiet")
        code, event = self.next("chat", timeout="2s")
        self.assertEqual(code, 124, event)

    def test_actions_in_another_tab_hide_nothing(self):
        self.keyed("chat", "--new-at", "end", "--debounce", "0")
        self.page("() => { let n = 0; const timer = setInterval(() => { window.incoming(`message ${++n}`);"
                  " if (n === 16) clearInterval(timer); }, 250); return true; }")
        self.ok("tab", "new", self.live.base + "/listen-chat.html")
        try:
            self.ok("click", "#draft")
            self.ok("replace", "#draft", "something in the other tab", "--submit")
            time.sleep(1)
            seen, skipped = [], 0
            for _ in range(16):
                code, event = self.next("chat", timeout="3s")
                if code:
                    break
                seen += [item["text"].split(" 10:42")[0] for item in event.get("items", [event])]
                skipped += event["skipped_self"]
                if len(seen) >= 16:
                    break
            self.assertEqual(seen, [f"message {n}" for n in range(1, 17)])
            self.assertEqual(skipped, 0)
        finally:
            self.live.run("tab", "close", "1")

    def test_key_reports_recycled_rows_and_text_filled_in_later(self):
        self.page("() => { window.incoming('first'); window.incoming('second'); return true; }")
        self.keyed("chat", "--new-at", "end", "--debounce", "600ms")
        self.page("() => window.rekeyLast('reused row')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("reused row"))
        self.page("() => window.incomingLate('filled in later')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("filled in later"), event)

    def test_key_treats_another_conversation_as_seen(self):
        self.page("() => { window.incoming('kept 1'); window.incoming('kept 2'); return true; }")
        self.keyed("chat", "--debounce", "0")
        self.page("() => window.openOtherChat()")
        self.page("() => window.recycle(2)")
        code, event = self.next("chat", timeout="3s")
        self.assertEqual(code, 124, event)
        self.page("() => window.incoming('after switching')")
        code, event = self.next("chat")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("after switching"))
        self.assertGreaterEqual(event.get("reattached", 0), 1)

    # -- page structure ----------------------------------------------------

    def test_replaced_container_is_followed(self):
        started = self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.assertTrue(started["follows_replacement"])
        self.page("() => window.swapList()")
        self.page("() => window.incoming('after swap')")
        code, event = self.next("inbox")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("after swap"))
        self.assertGreaterEqual(event.get("reattached", 0), 1)

    def test_bound_target_that_leaves_the_page_is_lost(self):
        started = self.start("css=#messages >> nth=0", "--name", "bound", "--on", "added")
        self.assertFalse(started["follows_replacement"])
        self.page("() => window.swapList()")
        code, event = self.next("bound")
        self.assertEqual((code, event["status"], event["reason"]), (3, "lost", "target_removed"))

    def test_shadow_dom_changes_are_seen(self):
        self.start("chat-thread", "--name", "shadow", "--on", "added", "--debounce", "0")
        self.page("() => window.shadowIncoming('from the shadow root')")
        code, event = self.next("shadow")
        self.assertEqual(code, 0)
        self.assertTrue(event["text"].startswith("from the shadow root"))

    def test_strict_csp_page(self):
        self.ok("goto", self.live.base + "/listen-csp.html")
        self.start("#messages", "--name", "csp", "--on", "added", "--debounce", "0")
        self.page("() => { const li = document.createElement('li'); li.textContent = 'csp ok';"
                  " document.getElementById('messages').append(li); return true; }")
        code, event = self.next("csp")
        self.assertEqual((code, event["text"]), (0, "csp ok"))

    def test_iframe_target_is_rejected(self):
        snapshot = self.ok("snapshot")
        link = re.search(r"\((\S+\.yml)\)", snapshot)
        path = self.live.cwd / link.group(1) if link else None
        text = path.read_text() if path and path.is_file() else snapshot
        ref = re.search(r"Inside frame.*?\[ref=(f\d+e\d+)\]", text)
        if not ref:
            self.skipTest("snapshot did not expose a frame ref")
        code, _, error = self.listen("start", ref.group(1), "--name", "frame")
        self.assertEqual(code, 1)
        self.assertIn("main frame only", error)

    def test_reload_reports_page_changed(self):
        self.start("#messages", "--name", "inbox", "--on", "added")
        self.ok("reload")
        code, event = self.next("inbox")
        self.assertEqual((code, event["reason"]), (3, "page_changed"))
        code, listing, _ = self.listen("list")
        self.assertEqual(listing["listeners"][0]["state"], "lost")

    def test_a_message_is_not_lost_when_its_list_leaves_the_page_and_someone_looks(self):
        self.start("css=#messages >> nth=0", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.page("() => { window.incoming('read me first'); return true; }")
        self.page("() => { document.querySelector('#messages').remove(); return true; }")
        for _ in range(2):
            code, listing, _ = self.listen("list")
            self.assertEqual((code, listing["listeners"][0]["state"], listing["listeners"][0]["pending"]), (0, "active", 1))
        code, event = self.next("inbox")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("read me first"))
        code, event = self.next("inbox")
        self.assertEqual((code, event["reason"]), (3, "target_removed"))

    def test_background_tab_still_delivers(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.ok("tab", "new", self.live.base + "/listen-csp.html")
        try:
            script = Path(self.live.output) / "background-tab.js"
            script.parent.mkdir(parents=True, exist_ok=True)
            script.write_text("async page => { const first = page.context().pages()[0];"
                              " await first.evaluate(() => window.incoming('while in background'));"
                              " return true; }")
            self.ok("run-code", f"--filename={script}")
            code, event = self.next("inbox")
            self.assertEqual((code, event["tab"]), (0, 0))
            self.assertTrue(event["text"].startswith("while in background"))
        finally:
            self.live.run("tab", "close", "1")

    def test_another_page_does_not_end_the_listening_by_accident(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        other = self.live.base + "/listen-csp.html"
        for command in (["open", other], ["goto", other], ["open", other, "--mobile"]):
            result = self.live.run(*command)
            self.assertEqual(result.returncode, 2, (command, result.stdout, result.stderr, self.listen("list")))
            self.assertIn("listening to this page (inbox)", result.stderr)
        self.page("() => window.incoming('still here')")
        self.assertEqual(self.next("inbox")[0], 0)
        self.listen("stop", "--all")
        self.ok("open", other)

    # -- concurrency and lifecycle -----------------------------------------

    def test_other_commands_run_while_next_waits(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        waiter = self.live.spawn("listen", "next", "inbox", "--timeout", "30s")
        try:
            time.sleep(2.5)
            started = time.monotonic()
            self.page("() => window.incoming('during wait')")
            self.assertLess(time.monotonic() - started, 6.0, "eval waited too long for the session lock")
            code, event, error = self.finish(waiter)
            self.assertEqual(code, 0, error[-800:])
            self.assertTrue(event["text"].startswith("during wait"))
        finally:
            if waiter.poll() is None:
                waiter.kill()

    def test_two_waiters_never_get_the_same_change(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        waiters = [self.live.spawn("listen", "next", "inbox", "--timeout", "40s") for _ in range(2)]
        try:
            time.sleep(2.5)
            self.page("() => window.incoming('alpha')")
            time.sleep(4)
            self.page("() => window.incoming('beta')")
            results = [self.finish(waiter) for waiter in waiters]
            self.assertEqual([code for code, _, _ in results], [0, 0])
            texts = sorted(event["text"].split()[0] for _, event, _ in results)
            self.assertEqual(texts, ["alpha", "beta"])
        finally:
            for waiter in waiters:
                if waiter.poll() is None:
                    waiter.kill()

    def test_stop_while_waiting_ends_next(self):
        self.start("#messages", "--name", "inbox", "--on", "added")
        waiter = self.live.spawn("listen", "next", "inbox", "--timeout", "30s")
        try:
            time.sleep(2.5)
            code, _, error = self.listen("stop", "inbox")
            self.assertEqual(code, 0, error)
            code, event, _ = self.finish(waiter)
            self.assertEqual((code, event["reason"]), (3, "stopped"))
        finally:
            if waiter.poll() is None:
                waiter.kill()

    def test_killed_next_loses_nothing(self):
        # The waiter is killed while its round is still running in the browser
        # process (inside a 3s debounce). That orphaned round must not consume the
        # queued change; the next call delivers it.
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "3s")
        self.page("() => window.incoming('queued before kill')")
        waiter = self.live.spawn("listen", "next", "inbox", "--timeout", "30s")
        time.sleep(1.5)
        waiter.kill()
        waiter.communicate(timeout=30)
        code, event = self.next("inbox", timeout="15s")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("queued before kill"))
        self.assertEqual(event["count"], 1)

    def test_killed_next_leaves_the_session_usable(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        waiter = self.live.spawn("listen", "next", "inbox", "--timeout", "30s")
        time.sleep(2.5)
        waiter.terminate()
        waiter.communicate(timeout=30)
        started = time.monotonic()
        self.page("() => window.incoming('after kill')")
        self.assertLess(time.monotonic() - started, 6.0)
        code, event = self.next("inbox")
        self.assertEqual(code, 0, event)
        self.assertTrue(event["text"].startswith("after kill"))

    def test_sequential_waits_never_repeat_a_change(self):
        self.start("#messages", "--name", "inbox", "--on", "added", "--debounce", "0")
        self.page("() => window.incoming('only once')")
        code, first = self.next("inbox")
        self.assertEqual(code, 0)
        code, again = self.next("inbox", timeout="3s")
        self.assertEqual((code, again["status"]), (124, "timeout"))
        self.page("() => window.incoming('second')")
        code, second = self.next("inbox")
        self.assertEqual(code, 0)
        self.assertGreater(second["seq"], first["seq"])

    def test_waiting_does_not_leak_files(self):
        self.start("#messages", "--name", "inbox", "--on", "added")
        before = set(self.live.output.rglob("interaction-*.js"))
        code, event = self.next("inbox", timeout="5s")
        self.assertEqual(code, 124)
        self.assertEqual(set(self.live.output.rglob("interaction-*.js")), before)
        state = self.live.home / ".local/state/pw-adapter/listen"
        self.assertEqual(sorted(path.name for path in state.glob("*.tmp")), [])

    def test_snapshots_stay_out_of_the_working_folder(self):
        self.page("() => window.incoming('private words')")
        self.ok("snapshot")
        self.assertFalse((self.live.cwd / ".playwright-cli").exists())
        private = self.live.output / "cli"
        if not support.WINDOWS:
            self.assertEqual(private.stat().st_mode & 0o777, 0o700)
        self.assertTrue(any(path.suffix == ".yml" for path in private.iterdir()))


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class ListenClosedSessionE2E(unittest.TestCase):
    def test_closing_the_browser_ends_a_waiting_next(self):
        live = LiveSession("bs-listen-close-")
        waiter = None
        try:
            result = live.run("open", live.base + "/listen-chat.html")
            self.assertEqual(result.returncode, 0, result.stderr[-800:])
            live.opened = True
            result = live.run("listen", "start", "#messages", "--name", "inbox")
            self.assertEqual(result.returncode, 0, result.stderr[-800:])
            waiter = live.spawn("listen", "next", "inbox", "--timeout", "60s")
            time.sleep(2.5)
            self.assertEqual(live.run("close", timeout=60).returncode, 0)
            live.opened = False
            started = time.monotonic()
            _, stderr = waiter.communicate(timeout=120)
            self.assertEqual(waiter.returncode, 1, stderr[-800:])
            self.assertLess(time.monotonic() - started, 100)
            self.assertRegex(stderr, r"closed while waiting|not open|timed out")
        finally:
            if waiter is not None and waiter.poll() is None:
                waiter.kill()
                waiter.communicate()
            live.close()


if __name__ == "__main__":
    unittest.main()
