"""The mail between the person in the page and the agent: both sides, without a browser."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from support import home

SCRIPTS = Path(__file__).parents[1] / "skills/browser-sense/scripts"
sys.path.insert(0, str(SCRIPTS))
import pw  # noqa: E402
import pw_notes as notes  # noqa: E402


class MailTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.mail = notes.Mail(self.root, "mine")
        self.mail.folder.mkdir(parents=True)

    def put(self, name: str, content: object = "") -> Path:
        path = self.mail.folder / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def show(self, process: int = 0) -> None:
        self.put("browser.json", {"pid": process or os.getpid()})

    def printed(self, action) -> tuple[object, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = action()
        return result, out.getvalue(), err.getvalue()

    def test_notes_come_in_order_and_only_once(self):
        self.put("in-1797925281300-b.json", {"text": "second", "at": 1797925281300, "tab": 1})
        self.put("in-1797925281200-a.json", {"text": "first 👋", "at": 1797925281200, "tab": None})
        self.put("in-1797925281100-c.json", "{ half a file")
        self.put("in-1797925281400-d.json", {"text": "no time", "at": "yesterday"})
        found, out, _ = self.printed(self.mail.deliver)
        self.assertTrue(found)
        self.assertEqual(json.loads(out), {"status": "note", "notes": [
            {"text": "first 👋", "at": "2026-12-22T07:41:21Z"},
            {"text": "second", "at": "2026-12-22T07:41:21Z", "tab": 1},
            {"text": "no time"},
        ]})
        self.assertEqual(self.printed(self.mail.deliver)[:2], (False, ""))

    def test_a_note_says_which_tab_that_page_is_now(self):
        at = {"text": "this one", "at": 1797925281200, "page": "b", "url": "https://example.test/b"}
        self.put("in-1797925281200-a.json", at)
        self.printed(self.mail.deliver)
        where = {"url": "https://example.test/b"}
        for order, expected in (
            (["a", "b", "c"], {"tab": 1, **where}),
            (["b", "c"], {"tab": 0, **where}),   # an earlier tab was closed, so the others moved up
            (["b"], {}),                          # the only tab
            (["a"], {"tab": None, **where}),      # that page is closed
        ):
            with self.subTest(order):
                self.put("tabs.json", {"order": order})
                said = self.mail.earlier()[0]
                self.assertEqual(said, {"text": "this one", "at": "2026-12-22T07:41:21Z", **expected})
        for broken in ("", "[]", '{"order": 3}'):  # nobody knows, so it does not say that the tab is closed
            with self.subTest(broken):
                self.put("tabs.json", broken)
                self.assertEqual(self.mail.earlier()[0], {"text": "this one", "at": "2026-12-22T07:41:21Z", **where})

    def test_the_last_notes_can_be_read_again(self):
        # A wait in the background printed the note, and nobody looked at its output.
        read = lambda: json.loads(self.printed(lambda: notes.notes([], self.mail))[1])  # noqa: E731
        self.assertEqual(read(), {"status": "none", "notes": []})
        for number in range(1, 8):
            self.put(f"in-179792528{number}000-a.json", {"text": f"note {number}", "at": 1797925280000 + number * 1000})
        self.assertEqual([note["text"] for note in read()["notes"]], [f"note {number}" for number in range(1, 8)])
        again = read()
        self.assertEqual((again["status"], again["notes"]), ("none", []))
        self.assertEqual([note["text"] for note in again["earlier"]], [f"note {number}" for number in range(3, 8)])
        self.assertEqual(again["earlier"][-1]["at"], "2026-12-22T07:41:27Z")
        self.assertFalse(self.printed(self.mail.deliver)[0])

    def test_a_note_that_could_not_be_printed_is_not_lost(self):
        self.put("in-1-a.json", {"text": "important", "at": 1})
        with mock.patch("builtins.print", side_effect=BrokenPipeError), self.assertRaises(BrokenPipeError):
            self.mail.deliver()
        self.assertEqual([note["text"] for _, note in self.mail.unread()], ["important"])

    def test_each_session_has_its_own_mail(self):
        self.put("in-1-a.json", {"text": "for mine", "at": 1})
        self.assertEqual(notes.Mail(self.root, "other").unread(), [])
        self.mail.forget()
        self.assertFalse(self.mail.folder.exists())
        self.mail.forget()

    def test_the_box_is_on_the_screen_only_while_its_browser_runs(self):
        self.assertFalse(self.mail.on_screen())
        self.show()
        self.assertTrue(self.mail.on_screen())
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.show(gone.pid)
        self.assertFalse(self.mail.on_screen())

    def test_the_agent_lets_the_person_finish(self):
        self.show()
        self.assertEqual(self.mail.person_first(), "")
        typing = self.put("typing")
        during = []

        def tick(_seconds):
            during.append(sorted(path.name for path in self.mail.folder.glob("agent-*")))
            if len(during) == 3:
                os.utime(typing, (time.time() - 60,) * 2)
        with mock.patch.object(notes.time, "sleep", tick):
            self.assertEqual(self.mail.person_first(), "")
        self.assertEqual(during, [[f"agent-{os.getpid()}.json"]] * 3)
        self.assertEqual(list(self.mail.folder.glob("agent-*")), [])

        self.put("typing")
        with mock.patch.object(notes.time, "sleep", lambda _: self.put("in-1-a.json", {"text": "stop", "at": 1})):
            self.assertIn("pw notes", self.mail.person_first())

    def test_the_agent_never_acts_while_the_person_is_still_writing(self):
        self.show()
        self.put("typing")
        with mock.patch.object(notes, "PATIENCE_SECONDS", 0):
            self.assertIn("still writing", self.mail.person_first())

    def test_a_person_without_a_window_is_not_waited_for(self):
        self.put("typing")
        with mock.patch.object(notes.time, "sleep", side_effect=AssertionError("waited")):
            self.assertEqual(self.mail.person_first(), "")

    def test_answers_are_short_and_need_a_window(self):
        self.assertEqual(self.printed(lambda: notes.say(["Hello"], self.mail))[0], 1)
        self.show()
        too_long = self.printed(lambda: notes.say(["x" * 401], self.mail))
        self.assertEqual(too_long[0], 2)
        self.assertIn("at most 400 characters", too_long[2])
        for blank in ([""], ["  "]):
            empty = self.printed(lambda: notes.say(blank, self.mail))
            self.assertEqual(empty[0], 2)
            self.assertIn("empty", empty[2])
            self.assertNotIn("at most 400", empty[2])
        self.assertEqual(self.printed(lambda: notes.say(["Seat", "14A 👋"], self.mail))[:2], (0, "Shown in the page.\n"))
        answers = list(self.mail.folder.glob("out-*.json"))
        self.assertEqual([json.loads(path.read_text(encoding="utf-8")) for path in answers], [{"text": "Seat 14A 👋"}])
        self.assertEqual([oct(path.stat().st_mode & 0o777) for path in answers], ["0o666" if os.name == "nt" else "0o600"])

    def test_answers_can_start_with_a_minus(self):
        self.show()
        for args, shown in (
            (["-draft"], "-draft"),
            (["-5%"], "-5%"),
            (["--foo"], "--foo"),
            (["-1"], "-1"),
            (["- item"], "- item"),
            (["--", "--json"], "--json"),
            (["--", "--help"], "--help"),
            (["--json", "Hello"], "Hello"),
            (["Hello", "--json"], "Hello"),
            (["--json", "-draft"], "-draft"),
            (["-draft", "--json"], "-draft"),
            (["Discount:", "-5%"], "Discount: -5%"),
            (["-draft", "ready"], "-draft ready"),
            (["Hello", "--", "-draft"], "Hello -draft"),
        ):
            with self.subTest(args=args):
                for path in self.mail.folder.glob("out-*.json"):
                    path.unlink()
                self.assertEqual(self.printed(lambda: notes.say(args, self.mail))[:2], (0, "Shown in the page.\n"))
                answers = [json.loads(path.read_text(encoding="utf-8"))["text"]
                           for path in self.mail.folder.glob("out-*.json")]
                self.assertEqual(answers, [shown])

    def test_answers_need_text_and_keep_help(self):
        self.show()
        for args in ([], ["--json"], ["--"], ["--json", "--"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit) as stopped:
                    notes.say(args, self.mail)
            self.assertEqual(stopped.exception.code, 2)
            self.assertIn("text", errors.getvalue())
        self.assertEqual(list(self.mail.folder.glob("out-*.json")), [])
        for args in (
            ["--help"], ["-h"], ["--help", "Hello"], ["Hello", "--help"],
            ["--help", "-draft"], ["-draft", "--help"], ["-draft", "-h"],
        ):
            with self.subTest(args=args), \
                    contextlib.redirect_stdout(io.StringIO()) as output, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    notes.say(args, self.mail)
            self.assertEqual(stopped.exception.code, 0)
            self.assertIn("pw say", output.getvalue())

    def test_ask_options_and_timeout(self):
        options = pw.ask_parser().parse_args(["Seat?", "--choice", "Window", "--choice", "Aisle", "--timeout", "2m"])
        self.assertEqual((options.choice, options.timeout), (["Window", "Aisle"], 120))
        with contextlib.redirect_stderr(io.StringIO()):
            for args in ([], [" "], ["Seat?", "--choice", " "], ["Seat?", "--timeout", "bad"]):
                with self.subTest(args=args), self.assertRaises(SystemExit):
                    pw.ask_parser().parse_args(args)

    def test_ask_needs_a_window_and_cleans_up_after_timeout(self):
        def ask():
            return self.mail.ask("Seat?", ["Window"], 0.001, contextlib.nullcontext())

        self.assertEqual(self.printed(ask)[0], 1)
        self.show()
        code, output, _ = self.printed(ask)
        self.assertEqual((code, json.loads(output)["status"]), (124, "timeout"))
        self.assertFalse((self.mail.folder / "ask.json").exists())

    def test_ask_puts_a_note_first(self):
        """What they wrote without having seen the question is no answer to it."""
        self.show()
        self.put("in-1797925281100-a.json", {"text": "window please", "at": 1797925281100})
        code, output, _ = self.printed(lambda: self.mail.ask("Seat?", ["Window"], 5, contextlib.nullcontext()))
        self.assertEqual((code, json.loads(output)["notes"][0]["text"]), (0, "window please"))
        self.assertEqual([path.name for path in self.mail.folder.glob("a*")], [], "nothing was asked")

        def write_while_it_waits(_seconds):
            self.assertTrue(self.mail.asking())
            self.put("in-1797925281200-b.json", {"text": "wait", "at": 1797925281200})

        with mock.patch.object(notes.time, "sleep", write_while_it_waits):
            code, output, _ = self.printed(lambda: self.mail.ask("Seat?", ["Window"], 5, contextlib.nullcontext()))
        self.assertEqual((code, json.loads(output)["notes"][0]["text"]), (0, "wait"))
        self.assertFalse(self.mail.asking())

    def test_an_answer_in_the_last_moment_counts(self):
        self.show()

        def answer_too_late(_seconds):
            asked = json.loads((self.mail.folder / "ask.json").read_text(encoding="utf-8"))
            self.put(f"answer-{asked['id']}.json", {"text": "Window"})
            time_is_up.return_value = 1000.0

        with mock.patch.object(notes.time, "monotonic", return_value=0.0) as time_is_up, \
                mock.patch.object(notes.time, "sleep", answer_too_late):
            code, output, _ = self.printed(lambda: self.mail.ask("Seat?", ["Window"], 5, contextlib.nullcontext()))
        self.assertEqual((code, json.loads(output)), (0, {"status": "answer", "answer": "Window"}))

    def test_say_through_main_keeps_text_after_separator(self):
        self.show()
        for argv, shown in (
            (["--session=test", "say", "-draft"], "-draft"),
            (["--session=test", "say", "--", "--json"], "--json"),
        ):
            for path in self.mail.folder.glob("out-*.json"):
                path.unlink()
            with self.subTest(argv=argv), \
                    mock.patch.object(pw, "prepared_environment", side_effect=dict), \
                    mock.patch.object(pw, "_refuse_sandbox"), \
                    mock.patch.object(pw, "command_lock", lambda *_: contextlib.nullcontext()), \
                    mock.patch.object(pw, "_mail", return_value=self.mail), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                code = pw._main(argv)
            self.assertEqual(code, 0)
            self.assertEqual(output.getvalue(), "Shown in the page.\n")
            answers = [json.loads(path.read_text(encoding="utf-8"))["text"]
                       for path in self.mail.folder.glob("out-*.json")]
            self.assertEqual(answers, [shown])

    def test_what_has_to_wait_for_a_note(self):
        self.put("in-1-a.json", {"text": "stop", "at": 1})
        environment = home(self.root)
        with mock.patch.object(pw, "_lock_root", return_value=self.root), \
                mock.patch.object(pw, "command_lock", lambda *_: contextlib.nullcontext()):
            for command in ("click", "goto", "open", "replace", "run-code", "close", "press"):
                with self.subTest(command), self.assertRaises(pw.NoteFirst), pw._turn("mine", command, environment):
                    self.fail("it acted before the agent read the note")
            for command in ("snapshot", "screenshot", "eval", "tab-list", "console"):
                with self.subTest(command), pw._turn("mine", command, environment):
                    pass
            with self.assertRaises(pw.NoteFirst), pw._turn("mine", "observe", environment, "click"):
                self.fail("it clicked before the agent read the note")

    def test_a_command_that_was_stopped_says_how_far_it_got(self):
        environment = home(self.root)
        with mock.patch.object(pw, "_lock_root", return_value=self.root), \
                mock.patch.object(pw, "command_lock", lambda *_: contextlib.nullcontext()):
            for steps, state in ((0, "Not done"), (3, "Stopped halfway")):
                with self.subTest(steps=steps):
                    with self.assertRaises(pw.NoteFirst) as caught, pw._turn("mine", "run-code", environment):
                        self.put("stopped.json", {"acted": steps})
                        self.put("in-1-a.json", {"text": "stop", "at": 1})
                    self.assertIn(f"{state}: `run-code`. The person wrote to you in the page.", str(caught.exception))
                    (self.mail.folder / "in-1-a.json").unlink()
            with self.assertRaises(pw.NoteFirst) as caught, pw._turn("mine", "click", environment):
                self.put("stopped.json", {"acted": 0})
            self.assertIn("Not done: `click`. The person started to write to you, and then sent nothing.", str(caught.exception))
            self.put("stopped.json", {"acted": 1})  # left behind by a command that was killed
            with pw._turn("mine", "click", environment):
                pass


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class BackgroundTests(unittest.TestCase):
    """`pw-guide.cjs` with a stand-in for Playwright's page."""

    HARNESS = r'''
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const {createGuide, instrument, readingTime} = require(process.argv[1]);
const folder = path.join(process.argv[2], 'mail');
// A busy computer can take a while to say that a file has changed.
const until = async done => { for (let i = 0; i < 200 && !done(); i++) await new Promise(next => setTimeout(next, 25)); };
const files = kind => fs.existsSync(folder) ? fs.readdirSync(folder).filter(name => name.startsWith(kind)) : [];
const guide = createGuide(folder);
function browserPage(context) {
  const heard = [], listeners = {}, passed = [], tab = {url: 'https://example.test/'};
  const page = {browserContext: context, mainFrame: () => ({url: () => tab.url}), on: (name, call) => listeners[name] = call, screenshotter: {_preparePageForScreenshot: async () => 'prepared'},
    mouse: {_buttons: new Set()}, keyboard: {_pressedKeys: new Set(), _keyDescriptionForString: key => ({code: `the ${key} key`})}};
  const session = {_page: page, _onBindingCalled: event => passed.push(event.name), _client: {send: async (method, params) => {
    const message = method === 'Runtime.evaluate' ? JSON.parse(params.expression.slice(8, -1)) : method;
    heard.push(message);
    if (message.act && !message.must && tab.writing) return {result: {value: 'writing'}};
  }}};
  return Object.assign(tab, {page, session, heard, listeners, passed, writing: false,
    tell: (message, contextId = 7) => session._onBindingCalled({name: '__browserSenseGuide', payload: JSON.stringify(message), executionContextId: contextId}),
    last: key => heard.filter(message => message && typeof message === 'object' && key in message).at(-1)?.[key]});
}
const added = [];
const context = {instrumentation: {addListener: listener => added.push(listener)}};
(async () => {
%s
})().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => guide.leave());
'''

    def node(self, code: str) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            result = subprocess.run(
                ["node", "-e", self.HARNESS % code, str(SCRIPTS / "pw-guide.cjs"), scratch],
                capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_note_goes_out_and_comes_back_as_read(self):
        self.node(r'''
const tab = browserPage(context);
await guide.install(tab.session);
assert.deepEqual(tab.heard, ['Runtime.addBinding', 'Page.addScriptToEvaluateOnNewDocument']);
assert.deepEqual(files('browser'), [], 'nothing is on the screen before the page says so');
tab.session._onBindingCalled({name: 'theirs', payload: 'not json'});
assert.deepEqual(tab.passed, ['theirs']);
tab.tell({type: 'ready'});
assert.equal(JSON.parse(fs.readFileSync(path.join(folder, 'browser.json'))).pid, process.pid);
const mode = place => process.platform === 'win32' ? 'private' : fs.statSync(place).mode & 0o777;
assert.ok(['private', 0o700].includes(mode(folder)));
assert.equal(tab.last('intro'), true);
tab.tell({type: 'draft', text: 'he', open: true, focused: true, active: true});
assert.deepEqual(files('typing'), ['typing']);
tab.tell({type: 'send', text: 'from an old page'}, 6);
assert.deepEqual(files('in-'), []);
tab.tell({type: 'send', text: '  hello  '});
tab.tell({type: 'draft', text: '', open: true, focused: true, active: false});
assert.deepEqual(files('typing'), []);
const [name] = files('in-');
const note = JSON.parse(fs.readFileSync(path.join(folder, name)));
assert.deepEqual([note.text, note.url], ['hello', 'https://example.test/']);
assert.ok(['private', 0o600].includes(mode(path.join(folder, name))));
assert.deepEqual(tab.last('talk').map(line => [line.from, line.text, line.read]), [['person', 'hello', false]]);
fs.rmSync(path.join(folder, name));
await until(() => tab.last('talk')[0].read);
assert.equal(tab.last('talk')[0].read, true);
assert.equal(tab.last('unseen'), 0);
''')

    def test_a_note_belongs_to_its_page_and_not_to_a_number(self):
        self.node(r'''
const [first, second, third] = [browserPage(context), browserPage(context), browserPage(context)];
const order = () => JSON.parse(fs.readFileSync(path.join(folder, 'tabs.json'))).order;
await guide.install(first.session);
await guide.install(second.session);
second.tell({type: 'ready'});
assert.equal(order().length, 2);
second.url = `data:text/html,${'x'.repeat(5000)}`;
second.tell({type: 'send', text: 'this one'});
const note = JSON.parse(fs.readFileSync(path.join(folder, files('in-')[0])));
assert.equal(note.url.length, 2000);
await guide.install(third.session);
assert.deepEqual([order().length, order().indexOf(note.page)], [3, 1]);
first.listeners.close();
assert.deepEqual([order().length, order().indexOf(note.page)], [2, 0]);
second.listeners.close();
assert.equal(order().includes(note.page), false);
// A Playwright without this call still delivers what the person wrote.
const odd = browserPage(context);
await guide.install(odd.session);
odd.page.mainFrame = undefined;
odd.tell({type: 'ready'});
odd.tell({type: 'send', text: 'still here'});
assert.ok(files('in-').some(name => JSON.parse(fs.readFileSync(path.join(folder, name))).text === 'still here'));
await guide.leave();
third.listeners.close();
assert.deepEqual(files('tabs'), [], 'a browser that is gone has no tabs');
''')

    def test_an_answer_is_shown_and_a_waiting_command_is_visible(self):
        self.node(r'''
const tab = browserPage(context);
await guide.install(tab.session);
tab.tell({type: 'ready'});
fs.writeFileSync(path.join(folder, 'out-1-a.json'), JSON.stringify({text: 'Seat 14A'}));
await until(() => tab.last('talk').length);
assert.deepEqual(tab.last('talk').map(line => [line.from, line.text]), [['agent', 'Seat 14A']]);
assert.deepEqual(files('out-'), []);
// It counts as new until the chat is opened, and stays in the chat when it is folded away again.
assert.equal(tab.last('unseen'), 1);
const draft = open => tab.tell({type: 'draft', text: '', open, focused: open, active: false});
draft(true);
assert.deepEqual([tab.last('unseen'), tab.last('talk').length], [0, 1]);
draft(false);
assert.deepEqual([tab.last('unseen'), tab.last('talk').length], [0, 0]);
draft(true);
assert.equal(tab.last('talk')[0].text, 'Seat 14A');
draft(false);
assert.equal(tab.last('mode'), 'working');
fs.writeFileSync(path.join(folder, `agent-${process.pid}.json`), JSON.stringify({doing: 'listening'}));
await until(() => tab.last('mode') === 'listening');
assert.equal(tab.last('mode'), 'listening');
fs.renameSync(path.join(folder, `agent-${process.pid}.json`), path.join(folder, 'agent-999999.json'));
await until(() => tab.last('mode') === 'working');
assert.equal(tab.last('mode'), 'working', 'a command that was killed does not listen any more');
assert.deepEqual(files('agent-'), []);
assert.ok(readingTime('Done.') >= 9000 && readingTime('x'.repeat(400)) <= 45000);
''')

    def test_the_page_is_told_what_the_agent_does(self):
        self.node(r'''
const tab = browserPage(context), other = browserPage(context);
await guide.install(tab.session);
await guide.install(other.session);
assert.equal(added.length, 1, 'one listener for the whole browser');
tab.tell({type: 'ready'});
other.tell({type: 'ready'});
const [listener] = added, target = {attribution: {page: tab.page}};
const call = (id, method) => ({metadata: {id, method}});
await listener.onBeforeInputAction(call(1, 'click'), target, {x: 5, y: 9});
assert.deepEqual([tab.last('act'), tab.last('at'), other.last('act')], ['mouse', {x: 5, y: 9}, '']);
listener.onAfterCall(call(0, 'evaluate'), target);
assert.equal(tab.last('act'), 'mouse', 'the click is still under way');
listener.onAfterCall(call(1, 'click'), target);
assert.equal(tab.last('act'), '');
for (const method of ['keyboardType', 'keyboardPress', 'fill', 'press', 'type']) {
  await listener.onBeforeInputAction(call(2, method), target);
  assert.equal(tab.last('act'), 'keys', method);
  listener.onAfterCall(call(2, method), target);
}
// The page hears which keys are the agent's, so that it can tell them from the person's.
for (const [method, params, keys] of [
  ['keyboardType', {text: 'Hé+\n'}, ['H', '+', 'Enter']], ['press', {key: 'Control++'}, ['the Control key', 'the + key']],
  ['keyboardDown', {key: 'Shift'}, ['the Shift key']], ['fill', {value: ''}, ['Delete']], ['fill', {value: 'x'}, []],
]) {
  await listener.onBeforeInputAction({metadata: {id: 2, method, params}}, target);
  assert.deepEqual(tab.last('keys'), keys, method);
  listener.onAfterCall(call(2, method), target);
}

const backend = {callTool: async (name, params) => params.run?.()};
guide.attend(backend, {});
await backend.callTool('browser_run_code_unsafe', {filename: '/tmp/interaction-1.js', run: async () => {
  assert.deepEqual([tab.last('act'), other.last('act')], ['script', 'script']);
  await listener.onBeforeInputAction(call(3, 'keyboardType'), target);
  assert.equal(tab.last('act'), 'keys');
  listener.onAfterCall(call(3, 'keyboardType'), target);
  assert.equal(tab.last('act'), 'script', 'it still looks what is under the cursor');
}});
assert.deepEqual([tab.last('act'), other.last('act')], ['', '']);
await backend.callTool('browser_run_code_unsafe', {filename: '/tmp/listen-1.js'});
assert.equal(other.heard.filter(message => message.act === 'script').length, 1, 'listening does not disturb the person');
await backend.callTool('browser_click', {run: () => listener.onBeforeInputAction(call(4, 'click'), target)});
assert.equal(tab.last('act'), '', 'the command is over, whatever became of the click');
''')

    def test_the_person_goes_first_in_the_middle_of_a_command(self):
        self.node(r'''
class Final extends Error {}
const tab = browserPage(context);
await guide.install(tab.session);
tab.tell({type: 'ready'});
const backend = {callTool: async (name, params) => params.run()}, client = {};
guide.attend(backend, client, Final);
const [listener] = added;
const click = id => listener.onBeforeInputAction({metadata: {id, method: 'click'}}, {attribution: {page: tab.page}});
const run = steps => backend.callTool('browser_run_code_unsafe', {run: steps});
const stopped = () => {
  const name = path.join(folder, 'stopped.json');
  if (!fs.existsSync(name)) return null;
  const {acted} = JSON.parse(fs.readFileSync(name));
  fs.rmSync(name);
  return acted;
};
const draft = (text, active) => tab.tell({type: 'draft', text, open: !!text, focused: true, active});

await assert.rejects(run(async () => { await click(1); await click(1); draft('n', true); await click(2); }), Final);
assert.equal(stopped(), 1, 'one step was done');
draft('', false);
await run(() => click(3));
assert.equal(stopped(), null, 'the person changed their mind');

tab.writing = true;
await assert.rejects(run(() => click(4)), Final, 'only the page knows about the last key yet');
assert.equal(stopped(), 0);
tab.writing = false;

tab.tell({type: 'send', text: 'stop'});
assert.equal(client.__pwNote, true);
tab.page.mouse._buttons.add('left');
await run(() => click(5));
assert.equal(stopped(), null, 'a mouse button that is down has to come up again');
tab.page.mouse._buttons.clear();
await assert.rejects(run(() => click(6)), Final);
assert.equal(stopped(), 0);
await assert.rejects(run(async () => { for (const name of files('in-')) fs.rmSync(path.join(folder, name)); await click(7); draft('x', true); await click(8); }), Final);
assert.equal(stopped(), 1, 'the note was read, and then the person wrote again');

const answer = await backend.callTool('browser_run_code_unsafe', {filename: '/tmp/interaction-1.js', run: () => assert.fail('it started')});
assert.deepEqual([answer.isError, answer.content[0].text], [true, '### Error\nError: The person is writing to you in the page.']);
assert.equal(stopped(), 0);
''')

    def test_pictures_and_videos_are_taken_without_the_box(self):
        self.node(r'''
const tab = browserPage(context);
await guide.install(tab.session);
tab.tell({type: 'ready'});
const backend = {callTool: async (name, params) => {
  if (params.picture) assert.equal(await tab.page.screenshotter._preparePageForScreenshot(), 'prepared');
  if (params.throws) throw Error('no encoder');
  return {isError: !!params.fails};
}};
guide.attend(backend, {});
await backend.callTool('browser_take_screenshot', {picture: true});
assert.deepEqual(tab.heard.filter(message => message.hidden !== undefined).map(message => message.hidden).slice(-2), [true, false]);
await backend.callTool('browser_start_video', {fails: true});
assert.equal(tab.last('hidden'), false, 'nothing is filmed');
await backend.callTool('browser_start_video', {throws: true}).catch(() => {});
assert.equal(tab.last('hidden'), false, 'nothing is filmed');
await backend.callTool('browser_start_video', {});
await backend.callTool('browser_click', {});
assert.equal(tab.last('hidden'), true);
tab.tell({type: 'ready'}, 8);
assert.equal(tab.last('hidden'), true, 'the next page is filmed without the box as well');
await backend.callTool('browser_stop_video', {});
assert.equal(tab.last('hidden'), false);
''')

    def test_the_light_goes_out_when_the_agent_leaves(self):
        self.node(r'''
const tab = browserPage(context);
await guide.install(tab.session);
tab.tell({type: 'ready'});
await guide.leave();
assert.equal(tab.last('gone'), true);
assert.deepEqual(files('browser'), []);
''')

    def test_the_browser_works_without_the_box_when_it_cannot_be_added(self):
        self.node(r'''
const events = [], recorder = {emit: name => events.push(name)};
assert.equal(instrument('a Playwright build this code has never seen', recorder, folder), 'a Playwright build this code has never seen');
assert.deepEqual(events, ['guide_unavailable']);
const broken = browserPage(context);
broken.session._client.send = async () => { throw Error('closed'); };
await guide.install(broken.session);
''')


if __name__ == "__main__":
    unittest.main()
