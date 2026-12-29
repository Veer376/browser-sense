"""Opt-in live tests for the light and the chat in the page: `python3 scripts/e2e.py guide`.

The chat is only shown in windows that someone can see. These tests switch it on in a headless
browser, and `person.js` plays the person with real mouse and key events.
"""

from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import shlex
import subprocess
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from test_listen_e2e import E2E, LiveSession, QuietHandler, last_json

PERSON = (Path(__file__).parent / "person.js").read_text(encoding="utf-8")
SKILL = (Path(__file__).parents[1] / "skills/browser-sense/SKILL.md").read_text(encoding="utf-8")


class ChatE2E(unittest.TestCase):
    """A browser with the chat, and a person who writes in it. The tests are in the classes below."""
    live: LiveSession

    @classmethod
    def setUpClass(cls):
        cls.live = LiveSession("bs-guide-")
        cls.live.env.update({"PW_GUIDE": "1", "PW_ACTION_VISUALS": "1"})
        cls.page_url = cls.live.base + "/guide.html"
        result = cls.live.run("open", cls.page_url)
        if result.returncode != 0:
            cls.live.close()
            raise RuntimeError("could not open the fixture: " + result.stderr[-800:])
        cls.live.opened = True

    @classmethod
    def tearDownClass(cls):
        cls.live.run("notes")
        cls.live.close()

    def setUp(self):
        self.live.run("notes")
        self.person("if (await box() && await part(node => node.nodeName === 'TEXTAREA')) { await openBox(); for (const _ of await typed()) await press('Backspace'); await press('Escape'); }")
        self.ok("goto", self.page_url)
        self.eventually(lambda: self.look(), "the box did not appear")

    # -- helpers -----------------------------------------------------------

    def ok(self, *args: str) -> str:
        result = self.live.run(*args)
        self.assertEqual(result.returncode, 0, f"{args[:2]}: {result.stdout[-300:]} {result.stderr[-800:]}")
        return result.stdout

    def person(self, steps: str, tab: int | None = None):
        """What the person does. It goes past `pw`, which would let the person go first."""
        script = self.live.cwd / f"person-{time.time_ns()}.js"
        page = "current" if tab is None else f"current.context().pages()[{tab}]"
        script.write_text(f"async current => {{\nconst page = {page};\n{PERSON}\n{steps}\n}}", encoding="utf-8")
        result = subprocess.run(
            [*support.playwright_cli(), f"--session={self.live.session}", "--raw", "run-code", f"--filename={script}"],
            env=self.live.env, cwd=self.live.cwd, encoding="utf-8", capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stdout[-800:] + result.stderr[-800:])
        return json.loads(result.stdout) if result.stdout.strip() else None

    def look(self) -> dict | None:
        return self.person("return look()")

    def eventually(self, check, message: str, seconds: float = 30):  # GitHub's machines are slow at times
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            found = check()
            if found:
                return found
            time.sleep(0.3)
        self.fail(message)

    def tell(self, text: str) -> None:
        self.person(f"await openBox(); await write({json.dumps(text)}); await press('Enter'); await wait(150)")

    def clock(self, code: str) -> None:
        """The chat's own clock. A press "at once" would otherwise depend on how fast this computer is."""
        self.person(f"""const worlds = [];
            cdp.on('Runtime.executionContextCreated', ({{context}}) => worlds.push(context));
            await cdp.send('Runtime.enable');
            // The frames of the chat and the card have a world with this name too.
            const {{frameTree}} = await cdp.send('Page.getFrameTree');
            const {{id}} = worlds.filter(({{name, auxData}}) => name === 'browser-sense' && auxData.frameId === frameTree.frame.id).pop();
            await cdp.send('Runtime.evaluate', {{expression: {json.dumps(code)}, contextId: id}});""")

    def paid(self) -> str:
        return self.ok("eval", "() => document.getElementById('paid').textContent")


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class GuideE2E(ChatE2E):
    # -- the person goes first ---------------------------------------------

    def test_ask_accepts_one_choice_across_tabs(self):
        self.ok("tab-new", self.page_url)
        waiting = self.live.spawn("ask", "Seat?", "--choice", "Window", "--choice", "Aisle", "--timeout", "40s")
        choice = "node => className(node) === 'choice' && text(node) === 'Aisle'"
        try:
            for tab in (0, 1):
                self.eventually(lambda: self.person(f"return !!await part({choice})", tab), "missing choice")
            self.assertEqual(self.live.run("ask", "Again?", "--timeout", "2s").returncode, 1)
            self.assertEqual(self.live.run("run-code", "async page => 1").returncode, 4)
            self.ok("eval", "() => window.attack(['Seat?', 'Aisle'])")
            self.assertTrue(self.person(f"return !!await part({choice})", 1))
            # Playwright's own mouse produces trusted events too. It must not answer.
            self.person(f"await page.mouse.click(...await middle({choice}))", 1)
            self.assertTrue(self.person(f"return !!await part({choice})", 1))
            self.person(f"await click(...await middle({choice}))", 1)
            output, error = waiting.communicate(timeout=10)
            self.assertEqual(waiting.returncode, 0, error)
            self.assertEqual(json.loads(output), {"status": "answer", "answer": "Aisle"})
            for tab in (0, 1):
                self.assertFalse(self.person("return !!await part(node => className(node) === 'choice')", tab))
            self.assertEqual(json.loads(self.ok("notes"))["status"], "none")
        finally:
            if waiting.poll() is None:
                waiting.kill()
                waiting.communicate()
            self.ok("tab-close", "1")

    def ask(self, *args: str) -> subprocess.Popen[str]:
        waiting = self.live.spawn("ask", *args, "--timeout", "60s")

        def stop():
            waiting.kill()
            waiting.communicate()

        self.addCleanup(stop)
        return waiting

    def answered(self, waiting: subprocess.Popen[str]) -> dict:
        output, error = waiting.communicate(timeout=20)
        self.assertEqual(waiting.returncode, 0, error)
        return json.loads(output)

    def asked(self) -> bool:
        return self.person("return !!await part(node => className(node) === 'choice')")

    def test_a_question_stays_when_the_chat_is_folded_away(self):
        self.person("await openBox(); await press('Escape')")
        waiting = self.ask("Which seat?", "--choice", "Window")
        self.eventually(self.asked, "missing choice")
        self.assertIn("listening", self.look()["is"], "the chat does not say that the agent waits")
        self.person("await openBox(); await wait(400); await press('Escape'); await wait(1500)")
        self.assertTrue(self.asked(), "folding the chat away took the question with it")
        self.tell("14A")
        self.assertEqual(self.answered(waiting), {"status": "answer", "answer": "14A"})

    def test_what_they_began_to_write_before_is_no_answer(self):
        self.person("await openBox(); await write('ok')")
        typing = self.live.home / f".local/state/pw-adapter/notes/{self.live.session}/typing"
        os.utime(typing, (time.time() - 60,) * 2)  # they stopped halfway, a while ago
        waiting = self.ask("Delete everything?", "--choice", "Yes")
        self.eventually(self.asked, "missing choice")
        self.person("await press('Enter')")
        said = self.answered(waiting)
        self.assertEqual((said["status"], said["notes"][0]["text"]), ("note", "ok"))
        self.eventually(lambda: not self.asked(), "the question is still there")

    def test_a_button_that_comes_up_under_a_press_was_not_meant(self):
        choice = "node => className(node) === 'choice'"

        self.clock("{ const now = performance.now(); performance.now = () => now; }")
        waiting = self.ask("Send it?", "--choice", "Yes")
        self.eventually(self.asked, "missing choice")
        self.person(f"await click(...await middle({choice})); await wait(300)")
        self.assertTrue(self.asked(), "it took the press for an answer")
        self.clock("delete performance.now")
        self.person(f"await wait(800); await click(...await middle({choice}))")
        self.assertEqual(self.answered(waiting), {"status": "answer", "answer": "Yes"})

    def test_the_introduction_does_not_move_a_button_away(self):
        choice = "node => className(node) === 'choice'"
        waiting = self.ask("Send it?", "--choice", "Yes")
        self.eventually(self.asked, "missing choice")
        self.clock("pwGuide({intro: true})")
        self.person("await page.evaluate(() => document.querySelector('x-pw-guide').remove())")  # and it comes back
        self.eventually(lambda: "intro" in (self.look() or {"is": []})["is"], "no introduction")
        self.person("await wait(500)")
        place = self.person(f"return await middle({choice})")
        time.sleep(7)  # without a question, the introduction folds itself away
        self.assertEqual(self.person(f"return await middle({choice})"), place)
        self.person(f"await click(...{json.dumps(place)})")
        self.assertEqual(self.answered(waiting), {"status": "answer", "answer": "Yes"})
        self.eventually(lambda: "intro" not in self.look()["is"], "the introduction stays for ever")

    def test_ask_timeout_removes_buttons_and_restores_notes(self):
        result = self.live.run("ask", "Continue?", "--choice", "Yes", "--timeout", "1s")
        self.assertEqual((result.returncode, json.loads(result.stdout)), (124, {"status": "timeout"}))
        self.eventually(lambda: "Continue?" not in str(self.look()["talk"]), "stale question")
        self.tell("After timeout")
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["text"], "After timeout")

    def test_ask_accepts_text_and_cancellation_restores_notes(self):
        waiting = self.live.spawn("ask", "Which seat?", "--timeout", "40s")
        self.eventually(lambda: "Which seat?" in str(self.look()["talk"]), "missing question")
        self.tell("14A")
        output, error = waiting.communicate(timeout=10)
        self.assertEqual(waiting.returncode, 0, error)
        self.assertEqual(json.loads(output), {"status": "answer", "answer": "14A"})
        waiting = self.live.spawn("ask", "Continue?", "--choice", "Yes")
        self.eventually(lambda: "Continue?" in str(self.look()["talk"]), "missing question")
        waiting.kill()
        waiting.communicate()
        self.eventually(lambda: "Continue?" not in str(self.look()["talk"]), "stale question")
        self.tell("New note")
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["text"], "New note")

    def test_a_note_comes_before_the_agents_next_step(self):
        self.tell("Not that one 👋 take the window seat")
        self.assertEqual(self.look()["talk"][-1], ["person", "Not that one 👋 take the window seat"])
        refused = self.live.run("click", "#pay")
        self.assertEqual(refused.returncode, 4, refused.stderr)
        self.assertIn("Not done: `click`", refused.stderr)
        self.assertNotIn("Diagnostic", refused.stderr)
        self.assertIn('"not paid"', self.paid())
        looked = self.live.run("snapshot")
        self.assertEqual(looked.returncode, 0)
        self.assertIn("pw notes", looked.stderr)

        note = json.loads(self.ok("notes"))
        self.assertEqual(note["status"], "note")
        self.assertEqual([item["text"] for item in note["notes"]], ["Not that one 👋 take the window seat"])
        self.assertRegex(note["notes"][0]["at"], r"^20\d\d-\d\d-\d\dT")
        again = json.loads(self.ok("notes"))
        self.assertEqual((again["status"], again["notes"]), ("none", []))
        self.assertEqual(again["earlier"][-1:], note["notes"])  # after those of the tests before this one
        self.eventually(lambda: self.look()["talk"][-1][0] == "person read", "the second tick never came")
        self.ok("click", "#pay")
        self.assertIn('"paid"', self.paid())

    def test_a_sign_in_wakes_the_agent_without_a_word(self):
        # The commands come from the skill's main page, so what an agent reads there is what is tested.
        advice = next(line for line in SKILL.splitlines() if "need to sign in" in line)
        start, following = (shlex.split(command)[1:] for command in re.findall(r"`(pw [^`]+)`", advice))
        self.ok(*start)
        wait = self.live.spawn(*following)
        self.eventually(lambda: "listening" in self.look()["is"], "the box never said that the agent listens")
        self.person("await page.evaluate(() => { location.href = location.pathname + '?signed-in'; }); await wait(300)")
        out, error = wait.communicate(timeout=20)
        self.assertEqual((wait.returncode, last_json(out)["reason"]), (3, "page_changed"), error)

    def test_the_agent_waits_while_the_person_writes(self):
        self.person("await openBox(); await write('Wait, I want')")
        click = self.live.spawn("click", "#pay")
        self.eventually(lambda: "waiting" in self.look()["is"], "the box never said that the agent waits")
        self.assertIsNone(click.poll())
        self.person("await write(' the other one'); await press('Enter')")
        _, error = click.communicate(timeout=20)
        self.assertEqual(click.returncode, 4, error)
        self.assertIn('"not paid"', self.paid())
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["text"], "Wait, I want the other one")

    def test_the_agent_goes_on_when_the_person_changes_their_mind(self):
        self.person("await openBox(); await write('hm')")
        click = self.live.spawn("click", "#pay")
        self.eventually(lambda: "waiting" in self.look()["is"], "the box never said that the agent waits")
        self.person("await press('Backspace'); await press('Backspace'); await press('Escape')")
        _, error = click.communicate(timeout=20)
        self.assertEqual(click.returncode, 0, error)
        self.assertIn('"paid"', self.paid())

    # -- a waiting agent ---------------------------------------------------

    def test_a_note_wakes_an_agent_that_waits_for_nothing_else(self):
        waiting = self.live.spawn("listen", "next", "--timeout", "40s")
        self.eventually(lambda: "listening" in self.look()["is"], "the box never said that the agent listens")
        self.assertEqual(self.look()["says"], "Listening")
        started = time.monotonic()
        self.tell("I am done, go on")
        output, error = waiting.communicate(timeout=20)
        self.assertEqual((waiting.returncode, last_json(output)["notes"][0]["text"]), (0, "I am done, go on"), error)
        self.assertLess(time.monotonic() - started, 6)
        self.eventually(lambda: "listening" not in self.look()["is"], "the box still says that the agent listens")

    def test_a_note_wakes_an_agent_that_listens_to_the_page(self):
        self.ok("listen", "start", "#paid", "--name", "paid")
        self.addCleanup(self.live.run, "listen", "stop", "--all")  # or the next tests cannot open their page
        waiting = self.live.spawn("listen", "next", "paid", "--timeout", "40s")
        self.eventually(lambda: "listening" in self.look()["is"], "the box never said that the agent listens")
        self.tell("Forget it")
        output, error = waiting.communicate(timeout=20)
        self.assertEqual((waiting.returncode, last_json(output)["status"]), (0, "note"), error)
        # The page itself is still listened to, and the box is not part of it.
        quiet = self.live.run("listen", "next", "paid", "--timeout", "1s")
        self.assertEqual(quiet.returncode, 124, quiet.stdout)

    def test_the_box_does_not_wake_a_listener_on_the_whole_page(self):
        self.ok("listen", "start", "--name", "all", "--on", "any", "--debounce", "0")
        self.person("await openBox(); await write('hello'); await press('Escape')")
        self.ok("say", "Hello yourself")
        quiet = self.live.run("listen", "next", "all", "--timeout", "2s")
        self.assertEqual(quiet.returncode, 124, quiet.stdout)
        self.ok("listen", "stop", "--all")

    # -- the agent answers -------------------------------------------------

    def test_the_answer_is_shown_in_the_page(self):
        self.tell("Which seat is it?")
        self.ok("notes")
        self.assertIn("Shown", self.ok("say", "14A, by the <b>window</b>."))
        self.eventually(lambda: self.look()["talk"][-1] == ["agent", "14A, by the <b>window</b>."], "no answer in the page")
        self.assertNotIn("14A", self.ok("eval", "() => document.documentElement.outerHTML + document.body.innerText"))

    def test_the_chat_folds_into_one_button(self):
        self.tell("Which seat is it?")
        self.ok("notes")
        self.person("await click(...await middle(node => className(node) === 'fold')); await wait(500)")
        folded = self.look()
        self.assertEqual(("open" in folded["is"], folded["talk"], folded["unseen"], folded["focused"]), (False, [], "", "BODY"))
        self.ok("say", "14A")
        self.eventually(lambda: self.look()["unseen"] == "1", "the button does not say that there is an answer")
        self.assertEqual(self.look()["talk"], [["agent", "14A"]])
        # A press on the answer opens the chat again, with all that was said.
        self.person("await click(...await middle(node => className(node) === 'agent')); await write('Good'); await wait(300)")
        now = self.look()
        self.assertEqual(("open" in now["is"], now["unseen"], now["typed"]), (True, "", "Good"))
        self.assertEqual(now["talk"][-2:], [["person read", "Which seat is it?"], ["agent", "14A"]])
        # It stays while they use the page, and only the fold button puts it away.
        self.person("await click(200, 200); await wait(300)")
        self.assertIn("open", self.look()["is"])
        self.person("await click(...await middle(node => className(node) === 'fold')); await wait(500); await click(...await middle(node => className(node) === 'button'))")
        self.assertEqual(self.look()["typed"], "Good")

    # -- the agent's own hands ---------------------------------------------

    def test_the_agent_clicks_and_types_through_an_open_box(self):
        self.person("await page.evaluate(() => document.getElementById('name').focus()); await openBox(); await write('draft')")
        self.assertEqual(self.look()["focused"], "X-PW-GUIDE")
        time.sleep(8.2)  # the person stopped writing
        self.ok("press", "Q")
        self.ok("click", "#pay")
        self.assertIn('"paid"', self.paid())
        self.assertIn('"Q"', self.ok("eval", "() => document.getElementById('name').value"))
        after = self.look()
        self.assertEqual((after["typed"], "open" in after["is"]), ("draft", True))
        # The agent has the focus now. The person just writes on.
        self.person("await write(' two'); await press('Backspace'); await write('o')")
        self.assertEqual(self.look()["typed"], "draft two")
        self.assertIn('"Q"', self.ok("eval", "() => document.getElementById('name').value"))
        self.assertEqual(self.person("return page.evaluate(() => window.seen.filter(([, , key]) => /^[two]$/.test(key)))"), [])
        # After a click on the page, keys are for the page again.
        self.person("await click(200, 200); await page.evaluate(() => document.getElementById('name').focus()); await write('R')")
        self.assertIn('"QR"', self.ok("eval", "() => document.getElementById('name').value"))
        self.assertEqual(self.look()["typed"], "draft two")

    def test_a_scripted_replacement_reaches_a_field_under_the_box(self):
        self.ok("eval", "() => { const field = document.createElement('input'); field.id = 'low'; field.value = 'old';"
                        " field.style.cssText = 'position:fixed;right:0;bottom:0;height:60px;width:340px;z-index:5';"
                        " document.body.append(field); }")
        self.person("await openBox()")
        time.sleep(8.2)
        self.ok("replace", "#low", "new")
        self.assertIn('"new"', self.ok("eval", "() => document.getElementById('low').value"))

    # -- the page ----------------------------------------------------------

    def test_a_page_cannot_read_or_write_a_note(self):
        self.ok("say", "The code is 7391")
        self.person("await openBox(); await write('secret'); await wait(200); await select()")
        tried = json.loads(self.live.run("--raw", "eval", "() => window.attack(['secret', '7391'])").stdout)
        self.assertEqual((tried["root"], tried["names"], tried["frames"], tried["stolen"]), ("null", [], 0, []))
        now = self.look()
        self.assertEqual(now["talk"][-1], ["agent", "The code is 7391"])
        self.assertEqual(now["typed"], "secret")
        seen = self.ok("eval", "() => JSON.stringify(window.seen)")
        for letter in "secrt":
            self.assertNotIn(f'\\"{letter}\\"', seen)
        self.person("await press('Enter')")
        notes = json.loads(self.ok("notes"))["notes"]
        self.assertEqual([note["text"] for note in notes], ["secret"])

    def test_a_pop_up_has_the_box_and_cannot_read_it_either(self):
        # This kind of pop-up keeps its window while the page moves in.
        self.ok("eval", "() => { window.open(location.href, '_blank', 'width=700,height=500'); return 1; }")
        self.eventually(lambda: self.person("return !!(await look())", tab=1), "no box in the pop-up")
        self.person("await openBox(); await write('zq'); await press('Enter'); await wait(150)", tab=1)
        self.assertEqual(self.person("return page.evaluate(() => window.seen.filter(([, , key]) => /[zq]/.test(key)))", tab=1), [])
        note = json.loads(self.ok("notes"))["notes"][0]
        self.assertEqual((note["text"], note["tab"]), ("zq", 1))
        self.ok("tab-close", "1")

    def test_the_box_comes_back_when_a_page_rewrites_itself(self):
        self.person("await openBox(); await write('half a')")
        self.person("await page.setContent('<h1>All new</h1><iframe srcdoc=\"<p>frame</p>\"></iframe>')")
        now = self.eventually(lambda: self.look(), "the box did not come back")
        self.assertEqual(now["typed"], "half a")
        self.person("await openBox(); await write(' thought'); await press('Enter')")
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["text"], "half a thought")
        self.assertIn("0", self.ok("eval", "() => document.querySelector('iframe').contentDocument.querySelectorAll('x-pw-guide').length"))
        # A page that throws it out all the time only gets it back now and then.
        self.ok("eval", "() => { window.back = 0; new MutationObserver(() => { const box = document.querySelector('x-pw-guide');"
                        " if (box) { window.back++; box.remove(); } }).observe(document.documentElement, {childList: true});"
                        " document.querySelector('x-pw-guide').remove(); return 1; }")
        time.sleep(3)
        times = int(self.ok("eval", "() => window.back").split("### Result")[1].split()[0])
        self.assertLess(times, 8)

    def test_a_draft_survives_another_page(self):
        self.person("await openBox(); await write('half a thought')")
        time.sleep(8.2)
        self.ok("goto", self.live.base + "/listen-csp.html")  # and a page with strict rules
        now = self.eventually(lambda: self.look(), "the box did not appear on a page with strict rules")
        self.assertEqual((now["typed"], "open" in now["is"]), ("half a thought", True))
        self.person("await write(', now whole'); await press('Enter')")
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["text"], "half a thought, now whole")

    def test_a_page_in_a_sandbox_has_the_light_and_no_chat(self):
        self.ok("goto", self.page_url + "?sandboxed")
        self.assertIn("mute", self.eventually(lambda: self.look(), "no light")["is"])
        self.ok("click", "#pay")
        self.assertIn('"paid"', self.paid())

    def test_pictures_and_snapshots_show_only_the_page(self):
        self.person("await openBox(); await write('hello')")
        with_box = self.live.cwd / "with.png"
        self.ok("screenshot", f"--output={with_box}")
        self.assertFalse(self.look()["hidden"])
        self.ok("eval", "() => document.querySelector('x-pw-guide').remove()")
        without = self.live.cwd / "without.png"
        self.person(f"await page.screenshot({{path: {json.dumps(str(without))}}})")
        self.assertEqual(hashlib.sha256(with_box.read_bytes()).hexdigest(), hashlib.sha256(without.read_bytes()).hexdigest())
        self.assertNotIn("agent", self.ok("snapshot").lower())
        self.assertIsNotNone(self.look(), "the box did not come back after the page removed it")

    def test_two_tabs_share_the_conversation(self):
        self.ok("tab-new", self.page_url)
        self.eventually(lambda: self.look(), "no box in the second tab")
        self.tell("From the second tab")
        self.assertEqual(json.loads(self.ok("notes"))["notes"][0]["tab"], 1)
        self.ok("tab-close", "1")

    def test_a_note_leads_to_its_page_after_another_tab_was_closed(self):
        address = self.live.base + "/listen-csp.html"
        self.ok("tab-new", address)
        self.ok("tab-new", self.page_url)
        self.eventually(lambda: self.person("return look()", tab=1), "no box in the second tab")
        self.person("await openBox(); await write('Compare this one'); await press('Enter'); await wait(150)", tab=1)
        self.person("await current.context().pages()[0].close(); await wait(300)")
        note = json.loads(self.ok("notes"))["notes"][0]
        self.assertEqual((note["text"], note["tab"], note["url"]), ("Compare this one", 0, address))
        found = self.ok("run-code", f"async page => page.context().pages()[{note['tab']}].url()")  # as references/cli.md says
        self.assertIn(address, found)
        self.person("await current.context().pages()[0].close(); await wait(300)")
        again = json.loads(self.ok("notes"))["earlier"][-1]
        self.assertEqual((again["text"], again["tab"], again["url"]), ("Compare this one", None, address))


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class SetupPageE2E(ChatE2E):
    """In a browser of its own: the chat introduces itself only until the person has used it once."""

    def test_the_setup_page_teaches_the_real_chat(self):
        """The commands that references/setup.md tells the agent to run."""
        website = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(
            QuietHandler, directory=str(Path(__file__).parents[1] / "website")))
        threading.Thread(target=website.serve_forever, daemon=True).start()
        self.addCleanup(website.server_close)
        self.addCleanup(website.shutdown)
        self.ok("goto", f"http://127.0.0.1:{website.server_port}/setup/")
        self.assertIn("intro", self.eventually(self.look, "the box did not appear")["is"])
        time.sleep(7)  # everywhere else the introduction folds itself away
        self.assertIn("intro", self.look()["is"])
        shown = "() => ['chrome', 'here', 'nobody', 'there'].filter(id => !document.getElementById(id).hidden).join()"
        self.assertIn('"here,there"', self.ok("eval", shown))

        self.tell("hi")
        note = json.loads(self.ok("listen", "next", "--timeout", "20s"))
        self.assertEqual((note["status"], note["notes"][0]["text"]), ("note", "hi"))
        self.ok("click", "#mark")
        self.ok("say", "Hi, I heard you.")
        self.assertIn('"It heard you"', self.ok("eval", "() => document.getElementById('title').textContent"))
        self.assertIn('"here"', self.ok("eval", shown))
        self.eventually(lambda: self.look()["talk"][-1] == ["agent", "Hi, I heard you."], "the answer did not appear")


@unittest.skipUnless(E2E, "Opt-in browser E2E (BROWSER_SENSE_E2E=1)")
class NoWindowE2E(unittest.TestCase):
    def test_a_browser_nobody_sees_has_no_box(self):
        live = LiveSession("bs-noguide-")
        try:
            self.assertEqual(live.run("open", live.base + "/guide.html").returncode, 0)
            live.opened = True
            time.sleep(0.5)
            self.assertIn("false", live.run("eval", "() => !!document.querySelector('x-pw-guide')").stdout)
            said = live.run("say", "Hello?")
            self.assertEqual((said.returncode, "chat" in said.stderr, "Diagnostic" in said.stderr), (1, True, False))
            waiting = live.run("listen", "next", "--timeout", "1s")
            self.assertEqual((waiting.returncode, "No active listeners" in waiting.stderr), (1, True))
        finally:
            live.close()


if __name__ == "__main__":
    unittest.main()
