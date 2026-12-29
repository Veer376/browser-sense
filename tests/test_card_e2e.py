"""Live tests for `pw card`: `python3 scripts/e2e.py card`.

A mail page, an agent that shows its own buttons next to the draft, and a person who presses them
(`person.js`, with real mouse and key events).
"""

from __future__ import annotations

import json
import unittest

from test_guide_e2e import ChatE2E
from test_listen_e2e import E2E, last_json

CARD = "node => /^card( done)?$/.test(className(node)) && (node.attributes || []).includes('group')"
FIELD = "node => node.nodeName === 'INPUT' && (node.attributes || []).includes('Or tell me what to change')"
AN_AGE = "{ const now = performance.now.bind(performance); performance.now = () => now() + 5000; }"


def button(word: str) -> str:
    return f"node => className(node) === 'press' && text(node) === {json.dumps(word)}"


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class CardE2E(ChatE2E):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.page_url = cls.live.base + "/mail.html"

    def setUp(self):
        self.live.run("card", "--clear")
        super().setUp()

    def show(self, *parts: str, at: tuple[str, ...] = ("--at", "#compose")) -> None:
        parts = parts or ("--text", "Your answer is ready.", "--button", "Send it", "--button", "Shorter", "--input", "Or tell me what to change")
        self.assertEqual(last_json(self.ok("card", "draft", *at, *parts)), {"status": "shown", "card": "draft"})

    def card(self) -> str | None:
        return self.person(f"const card = await part({CARD}); return card && text(card)")

    def press(self, word: str) -> None:
        self.person(f"await wait(900); await click(...await middle({button(word)})); await wait(200)")

    def heard(self, timeout: str = "30s") -> tuple[int, dict]:
        result = self.live.run("listen", "next", "--timeout", timeout)
        return result.returncode, last_json(result.stdout) or {"stderr": result.stderr}

    def assert_silent(self, message: str) -> None:
        self.assertEqual(self.heard("1s")[0], 124, message)

    def test_a_draft_from_the_first_card_to_the_sent_mail(self):
        self.show()
        self.press("Shorter")
        self.assertIn("Waiting for your agent", self.card())
        self.assertEqual(self.live.run("click", ".row").returncode, 4, "the press comes before the agent's next click")
        code, press = self.heard()
        self.assertEqual((code, press["status"], press["card"], press["button"], press["input"]), (0, "press", "draft", "Shorter", ""))
        self.eventually(lambda: "Working" in self.card(), "the card does not say that the agent has heard it")

        self.show("--text", "Shorter now. Better?", "--button", "Send it", "--input", "Or tell me what to change", at=())
        self.person(f"await wait(900); await click(...await middle({FIELD})); await write('say hi to Jonas'); await press('Enter'); await wait(200)")
        press = self.heard()[1]
        self.assertEqual((press["button"], press["input"]), (None, "say hi to Jonas"))

        self.show("--text", "Ready?", "--button", "Send it", at=())
        self.person(f"await wait(900); const at = await middle({button('Send it')}); await click(...at); await click(...at); await wait(200)")
        self.assertEqual(self.heard()[1]["button"], "Send it")
        self.assert_silent("two quick presses are one")
        self.assertEqual(self.ok("--raw", "eval", "() => window.wasSent || 0").strip(), "0", "only the agent sends")
        self.ok("click", "#send")
        self.assertEqual(self.ok("--raw", "eval", "() => window.wasSent").strip(), "1")
        self.eventually(lambda: self.card() is None, "the draft is gone, but the card is not")
        self.assert_silent("the agent itself has closed the draft, so that is no news")

    def test_only_a_person_can_press(self):
        self.show()
        seen = self.ok("--raw", "eval", """() => {
            const host = document.querySelector('x-pw-guide'), {left, top} = compose.getBoundingClientRect();
            for (const type of ['pointerdown', 'mousedown', 'mouseup', 'click'])
                host.dispatchEvent(new MouseEvent(type, {bubbles: true, clientX: left - 200, clientY: top + 60}));
            return [host.shadowRoot, host.textContent, window.length].join('|');
        }""")
        self.assertEqual(json.loads(seen), "||0", "the website can look into the card")
        self.assert_silent("the website pressed a button")
        self.person(f"await wait(900); await page.mouse.click(...await middle({button('Send it')}))")
        self.assert_silent("the agent pressed its own button")
        self.assertIn("Send it", self.card())

    def test_a_press_that_was_not_meant(self):
        self.clock("{ const now = performance.now(); performance.now = () => now; }")
        self.show()
        self.person(f"await click(...await middle({button('Send it')})); await wait(200)")
        self.assert_silent("the card came up under a press")
        self.clock("delete performance.now")
        self.clock(AN_AGE)
        self.person(f"""await wait(500);
            const [x, y] = await middle({button('Send it')});
            const push = to => page.evaluate(to => document.querySelector('x-pw-guide').style.setProperty('transform', to, 'important'), to);
            await push('translateX(150px)');
            await click(x + 150, y);
            await push('none');
            await wait(500);
            const fade = to => page.evaluate(to => document.querySelector('x-pw-guide').style.setProperty('opacity', to, 'important'), to);
            await fade('0.01');
            await wait(500);
            await click(x, y);
            await fade('1');
            await wait(200);""")
        self.assert_silent("the website pushed the card under the mouse, or made it invisible")
        self.press("Send it")
        self.assertEqual(self.heard()[1]["button"], "Send it")

    def test_the_person_can_close_it(self):
        self.show()
        self.person("await wait(900); await click(...await middle(node => className(node) === 'close')); await wait(300)")
        self.assertIsNone(self.card())
        code, event = self.heard()
        self.assertEqual((code, event["status"], event["card"]), (0, "closed", "draft"))

    def test_the_card_belongs_to_its_place(self):
        self.show()
        self.ok("eval", "() => { compose.replaceWith(compose.cloneNode(true)); }")
        self.press("Shorter")
        self.assertEqual(self.heard()[1]["button"], "Shorter", "the page has drawn the draft again")

        self.show("--button", "Send it", at=())
        self.ok("eval", "() => { compose.remove(); }")
        code, event = self.heard()
        self.assertEqual((code, event["status"], event["card"]), (3, "lost", "draft"))
        self.assertIsNone(self.card())

        self.ok("goto", self.page_url)
        self.eventually(lambda: self.look(), "the box did not appear")
        self.show()
        self.ok("goto", self.live.base + "/guide.html")
        self.assertEqual(self.heard()[0], 3, "another page came")

    def test_it_is_as_large_as_the_text_next_to_it(self):
        sizes = []
        for pixels in (11, 14, 18):
            self.ok("eval", f"() => {{ document.body.style.fontSize = '{pixels}px'; }}")
            self.show()
            sizes.append(self.person(f"""const {{object}} = await cdp.send('DOM.resolveNode', {{backendNodeId: (await part({CARD})).backendNodeId}});
                return (await cdp.send('Runtime.callFunctionOn', {{objectId: object.objectId, functionDeclaration: 'function() {{ return this.style.fontSize }}'}})).result.value"""))
        self.assertEqual(sizes, ["13px", "14px", "16px"], "it follows the page, but stays readable")

    def test_it_says_why_there_is_no_card(self):
        for args, word in ((("--at", "#nope"), "not found"), (("--at", ".row"), "ambiguous"), (("--at", "#sent"), "not visible"), ((), "--at")):
            result = self.live.run("card", *args, "--button", "Yes")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn(word, result.stdout + result.stderr)
        self.ok("eval", "() => { const box = document.createElement('dialog'); document.body.append(box); box.showModal(); }")
        self.addCleanup(self.ok, "goto", self.page_url)  # nobody can use the chat behind a dialog
        result = self.live.run("card", "--at", "#compose", "--button", "Yes")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dialog", result.stderr)
        self.assertIsNone(self.card())

    def test_a_running_listener_hears_a_press_too(self):
        self.ok("listen", "start", "#list", "--name", "mails")
        self.addCleanup(self.live.run, "listen", "stop", "--all")
        self.show()
        self.press("Shorter")
        self.assertEqual(self.heard()[1]["button"], "Shorter")


if __name__ == "__main__":
    unittest.main()
