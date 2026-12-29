"""Live tests for `pw listen start --reload`: `python3 scripts/e2e.py reload`.

A small website decides what each visit shows. Nothing here depends on how long a step takes:
a slow computer only makes the tests longer.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from test_listen_e2e import E2E, LiveSession, last_json

PENDING, SHIPPED = "<p id=order>pending</p>", "<p id=order>shipped</p>"
LONG = "<p>" + "word " * 200 + "</p>"
# As many apps do it: first nothing, then "Loading", then the text.
APP = """<div id=app></div><script>
setTimeout(() => app.innerHTML = '<p id=order>Loading</p>', 200);
setTimeout(() => app.innerHTML = '%s', 600);
</script>"""


class Site(BaseHTTPRequestHandler):
    page = staticmethod(lambda visit: PENDING)
    asked: list[str] = []
    away = False
    status = 200
    let_go = threading.Event()

    def do_GET(self):
        if self.path == "/favicon.ico":
            return self.send_error(404)
        if Site.away:
            return self.connection.close()
        Site.asked.append(f"{self.command} {self.path}")
        Site.let_go.wait(20)
        body = Site.page(len(Site.asked)).encode()
        self.send_response(Site.status)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, *_args):
        pass


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class ReloadE2E(unittest.TestCase):
    live: LiveSession

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.live = LiveSession("bs-reload-")
        cls.live.env["PW_LISTEN_MIN_RELOAD_SECONDS"] = "0.5"
        Site.let_go.set()
        result = cls.live.run("open", cls.base)
        if result.returncode != 0:
            cls.live.close()
            raise RuntimeError("could not open the fixture: " + result.stderr[-800:])
        cls.live.opened = True

    @classmethod
    def tearDownClass(cls):
        cls.live.close()
        cls.server.shutdown()
        cls.server.server_close()

    def visit(self, page, *start: str) -> None:
        self.live.run("listen", "stop", "--all")
        Site.page, Site.away, Site.status = staticmethod(page), False, 200
        Site.let_go.set()
        Site.asked.clear()
        self.ok("goto", self.base)
        if start:
            self.ok("listen", "start", *start, "--name", "order", "--reload", "1s")

    def ok(self, *args: str) -> str:
        result = self.live.run(*args)
        self.assertEqual(result.returncode, 0, (args, result.stdout, result.stderr))
        return result.stdout

    def next(self, timeout: str = "60s") -> tuple[int, dict]:
        result = self.live.run("listen", "next", "order", "--timeout", timeout)
        return result.returncode, last_json(result.stdout) or {"stderr": result.stderr}

    def test_a_page_that_draws_itself_late(self):
        self.visit(lambda visit: APP % (PENDING if visit < 4 else SHIPPED), "#order")
        code, event = self.next()
        self.assertEqual((code, event["kind"], event["before"], event["text"]), (0, "reload", "pending", "shipped"), event)
        self.assertEqual(len(Site.asked), 4)

    def test_a_change_far_down_in_a_long_text(self):
        self.visit(lambda visit: f"{LONG}<p>{'nothing' if visit < 3 else 'a slot is free'}</p>{LONG}", "body")
        code, event = self.next()
        self.assertEqual(code, 0, event)
        self.assertIn("a slot is free", event["text"])
        self.assertIn("nothing", event["before"])
        self.assertLessEqual(len(event["text"]), 300)

    def test_what_somebody_typed_stays(self):
        # As in React: the page writes the text into the attribute too, so the field looks untouched.
        field = "<input id=name autofocus oninput=\"this.setAttribute('value', this.value)\">"
        self.visit(lambda visit: field + (PENDING if visit < 3 else SHIPPED), "#order")
        self.ok("click", "#name")
        self.ok("type", "half a sentence")
        code, event = self.next("4s")
        self.assertEqual((code, event["not_reloaded"]), (124, "somebody typed in the page"), event)
        self.assertEqual(json.loads(self.ok("--raw", "eval", "() => document.getElementById('name').value")), "half a sentence")
        self.assertEqual(len(Site.asked), 1)
        self.ok("fill", "#name", "")
        code, event = self.next()
        self.assertEqual((code, event["text"]), (0, "shipped"), event)

    def test_a_form_is_never_sent_again(self):
        self.visit(lambda visit: f"<form method=post action=/buy><button id=buy>Buy</button></form>{PENDING if visit < 4 else SHIPPED}")
        self.ok("click", "#buy")
        self.ok("listen", "start", "#order", "--name", "order", "--reload", "1s")
        self.assertEqual(self.next()[0], 0)
        self.assertEqual(Site.asked, ["GET /", "POST /buy", "GET /buy", "GET /buy"])

    def test_it_never_reloads_another_page(self):
        self.visit(lambda visit: PENDING, "#order")
        self.ok("eval", "() => { location.href = '/other'; }")
        code, event = self.next()
        self.assertEqual((code, event["reason"]), (3, "page_changed"), event)
        self.assertEqual(Site.asked, ["GET /", "GET /other"])

    def test_it_waits_until_the_website_is_back(self):
        for trouble in ({"away": True}, {"status": 503}):
            with self.subTest(trouble=trouble):
                self.visit(lambda visit: PENDING, "#order")
                for name, value in trouble.items():
                    setattr(Site, name, value)
                Site.page = staticmethod(lambda visit: "<h1>Sorry</h1>")
                code, event = self.next("4s")
                self.assertEqual(code, 124, event)
                self.assertIn("503" if "status" in trouble else "net::", event["not_reloaded"])
                row = last_json(self.ok("listen", "list"))["listeners"][0]
                self.assertEqual((row["state"], row["not_reloaded"]), ("active", event["not_reloaded"]))
                Site.away, Site.status, Site.page = False, 200, staticmethod(lambda visit: SHIPPED)
                code, event = self.next()
                self.assertEqual((code, event["before"], event["text"]), (0, "pending", "shipped"), event)

    def test_a_page_that_comes_back_by_itself_is_not_loaded_again(self):
        """Chrome loads an error page again on its own after some seconds, and somebody may type in it then."""
        def now_is_the_time():
            path = self.live.home / f".local/state/pw-adapter/listen/{self.live.session}.json"
            known = json.loads(path.read_text(encoding="utf-8"))
            known["listeners"]["order"]["next_reload_at"] = 0
            path.write_text(json.dumps(known), encoding="utf-8")

        self.visit(lambda visit: PENDING)
        self.ok("listen", "start", "#order", "--name", "order", "--reload", "10m")
        now_is_the_time()
        Site.away = True
        self.assertIn("net::", self.next("4s")[1]["not_reloaded"])
        Site.away, Site.page = False, staticmethod(lambda visit: "<input id=name>" + SHIPPED)
        self.ok("goto", self.base)
        self.ok("fill", "#name", "mine")
        now_is_the_time()
        code, event = self.next()
        self.assertEqual((code, event.get("before"), event.get("text")), (0, "pending", "shipped"), event)
        self.assertEqual(json.loads(self.ok("--raw", "eval", "() => document.getElementById('name').value")), "mine")

    def test_a_target_that_is_gone_is_lost(self):
        self.visit(lambda visit: PENDING if visit < 2 else "<h1>Please sign in</h1>", "#order")
        code, event = self.next()
        self.assertEqual((code, event["reason"]), (3, "target_removed"), event)

    def test_a_change_without_a_reload_is_told_once(self):
        self.visit(lambda visit: PENDING if visit < 2 else SHIPPED, "#order")
        self.ok("eval", "() => { setTimeout(() => { order.textContent = 'shipped'; }, 0); }")
        code, event = self.next()
        self.assertEqual((code, event["text"]), (0, "shipped"), event)
        self.assertNotEqual(event["kind"], "reload")
        self.assertEqual(self.next("5s")[0], 124, "the reload told it a second time")
        self.assertGreater(len(Site.asked), 1)

    def test_a_wait_that_is_stopped_in_the_middle_loses_nothing(self):
        self.visit(lambda visit: PENDING if visit < 2 else SHIPPED, "#order")
        Site.let_go.clear()
        waiting = self.live.spawn("listen", "next", "order", "--timeout", "60s")
        end = time.monotonic() + 60
        while len(Site.asked) < 2:
            self.assertLess(time.monotonic(), end, "it did not reload")
            time.sleep(0.05)
        waiting.kill()
        waiting.communicate()
        Site.let_go.set()
        code, event = self.next()
        self.assertEqual((code, event["before"], event["text"]), (0, "pending", "shipped"), event)


if __name__ == "__main__":
    unittest.main()
