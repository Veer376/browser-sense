"""Live, standalone browser checks for the point overlay."""
import json
import time
import unittest

from test_listen_e2e import E2E, LiveSession, last_json


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class PointE2E(unittest.TestCase):
    def setUp(self):
        self.live = LiveSession("bs-point-")
        self.addCleanup(self.live.close)
        self.ok("open", self.live.base + "/point.html")
        self.live.opened = True

    def ok(self, *args):
        result = self.live.run(*args)
        self.assertEqual(result.returncode, 0, (args, result.stderr, result.stdout))
        return result.stdout

    def report(self, selector="#total"):
        return json.loads(self.ok("--raw", "eval", f"() => window.pointReport({json.dumps(selector)})"))

    def eventually(self, selector, fits, message):
        end = time.monotonic() + 20
        while not fits(state := self.report(selector)):
            self.assertLess(time.monotonic(), end, (message, state))

    def test_point_tracks_scroll_and_clear_without_waking_a_listener(self):
        ok, report = self.ok, self.report

        def pending():
            return last_json(ok("listen", "list"))["listeners"][0]["pending"]

        original = report()
        ok("listen", "start", "html", "--name", "page", "--on", "added,removed,text")
        message = "<b>Before tax</b>"
        ok("point", "#total", message)
        drawn = report()
        self.assertEqual(drawn["hosts"], 1)
        self.assertEqual(drawn["body"], original["body"])
        self.assertTrue(drawn["closed"])
        self.assertEqual(drawn["label"], message)
        self.assertFalse(drawn["labelHasMarkup"])
        self.assertAlmostEqual(drawn["ringY"], drawn["targetY"] - 4, delta=1)
        self.assertEqual(pending(), 0)

        ok("eval", "() => { window.scrollTo(0, 120); return true; }")
        scrolled = report()
        self.assertLess(scrolled["targetY"], drawn["targetY"])
        self.assertAlmostEqual(scrolled["ringY"], scrolled["targetY"] - 4, delta=1)
        self.assertAlmostEqual(scrolled["labelY"] - drawn["labelY"],
                               scrolled["targetY"] - drawn["targetY"], delta=1)
        ok("point", "#total", "Replacement label")
        self.assertEqual(report()["hosts"], 1)
        self.assertEqual(report()["label"], "Replacement label")
        ok("point", "--clear")
        ok("point", "--clear")
        cleared = report()
        self.assertEqual(cleared["hosts"], 0)
        self.assertEqual(cleared["body"], original["body"])
        self.assertEqual(pending(), 0)

        ok("eval", "() => { const p=document.createElement('p'); p.textContent='Real page update'; document.body.append(p); }")
        news = last_json(ok("listen", "next", "page", "--timeout", "5s"))
        self.assertEqual(news["text"], "Real page update")

    def test_the_ring_stays_on_its_element_when_the_page_moves_it(self):
        def on_it(state):
            return state["visible"] and abs(state["ringY"] - state["targetY"] + 4) <= 1

        self.ok("point", "#row", "This one")
        self.assertTrue(on_it(self.report("#row")))
        self.ok("eval", "() => { const p = document.createElement('p'); p.textContent = 'New'; row.before(p); return true; }")
        self.eventually("#row", on_it, "a new row above it left the ring on the wrong row")
        self.ok("eval", "() => { box.scrollTop = 400; return true; }")
        self.eventually("#row", lambda state: not state["visible"], "the row is out of sight, but the ring is not")
        self.ok("eval", "() => { box.scrollTop = 0; return true; }")
        self.eventually("#row", on_it, "the ring did not come back with its row")

        self.ok("point", "#link", "This link")
        self.ok("eval", "() => { link.remove(); return true; }")
        self.eventually("#link", lambda state: state["hosts"] == 0, "the link is gone, but the ring is not")

    def test_it_never_says_pointed_when_nobody_can_see_the_ring(self):
        self.ok("eval", "() => { scrollTo(0, 0); box.style.marginTop = '3000px'; return true; }")
        self.ok("point", "#row", "Far down")
        far = self.report("#row")
        self.assertTrue(far["visible"] and far["inWindow"], far)

        hidden = self.live.run("point", "#hidden", "Not there")
        self.assertEqual(hidden.returncode, 1, hidden.stdout)
        self.assertIn("target is not visible", hidden.stdout + hidden.stderr)

        self.assertFalse(self.report("#row")["onTop"])
        self.ok("eval", "() => { dialog.showModal(); return true; }")
        self.ok("point", "#yes", "Press this")
        self.assertTrue(self.report("#yes")["onTop"], "the dialog covers the ring")
