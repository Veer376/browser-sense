"""Live, standalone browser checks for the point overlay."""
import json
import unittest

from test_listen_e2e import E2E, LiveSession, last_json


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class PointE2E(unittest.TestCase):
    def test_point_tracks_scroll_and_clear_without_waking_a_listener(self):
        live = LiveSession("bs-point-")
        self.addCleanup(live.close)

        def ok(*args):
            result = live.run(*args)
            self.assertEqual(result.returncode, 0, (args, result.stderr, result.stdout))
            return result.stdout

        def report():
            return json.loads(ok("--raw", "eval", "() => window.pointReport()"))

        def pending():
            return last_json(ok("listen", "list"))["listeners"][0]["pending"]

        ok("open", live.base + "/point.html")
        live.opened = True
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
