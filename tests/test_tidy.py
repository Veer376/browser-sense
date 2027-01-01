"""`pw-tidy.cjs` with a stand-in for Playwright and a clock that the test moves. The real thing: test_own_chrome_e2e.py."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from support import Scratch

SCRIPT = Path(__file__).parents[1] / "skills/browser-sense/scripts/pw-tidy.cjs"


@unittest.skipUnless(shutil.which("node"), "Node.js required")
class TidyTests(unittest.TestCase):
    HARNESS = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createTidy, instrument} = require(process.argv[1]);
const folder = process.argv[2];
let now = 1e12;
Date.now = () => now;
const minutes = count => { now += count * 60000; };
const handlers = {};
const made = [];
function page(name, {opener = null, looked = false} = {}) {
  const on = {};
  const it = {name, closed: false, looked, mainFrame: () => it, url: () => `https://${name}.example/`, opener: async () => opener,
    on: (event, does) => { on[event] = does; }, goes: () => on.framenavigated(it),
    evaluate: async () => it.looked ? 'visible' : 'hidden', close: async () => { it.closed = true; on.close(); }};
  made.push(it);
  return it;
}
const first = page('first');
const backend = {_context: {currentTab: () => ({page: backend.at})}, at: first, callTool: async (name, params) => params.does?.()};
let ended = 0;
const tidy = createTidy(folder, 5 * 60000);
tidy.attend(backend, {pages: () => [first], on: (event, does) => { handlers[event] = does; }});
tidy.end = async () => { ended++; };
const arrives = async (...args) => { const it = page(...args); await handlers.page(it); return it; };
const call = (name, params = {}) => backend.callTool(name, params);
const open = () => made.filter(each => !each.closed).map(each => each.name);
'''

    def setUp(self):
        self.scratch = Scratch()
        self.addCleanup(self.scratch.cleanup)
        self.folder = Path(self.scratch.name) / "notes" / "one"
        self.folder.mkdir(parents=True)

    def node(self, steps: str):
        code = self.HARNESS + "(async () => {" + steps + "})().then(() => process.exit(0), error => { console.error(error); process.exit(1); });"
        result = subprocess.run(["node", "-e", code, str(SCRIPT), str(self.folder)], capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_five_quiet_minutes(self):
        self.node(r'''
await call('browser_navigate');
minutes(4.9); await tidy.look(); assert.deepEqual(open(), ['first']);
await call('browser_snapshot');
minutes(4.9); await tidy.look(); assert.deepEqual(open(), ['first'], 'every command starts the clock again');
minutes(0.2); await tidy.look(); assert.deepEqual([open(), ended], [[], 1]);
assert.deepEqual(JSON.parse(fs.readFileSync(folder + '/quiet.json')), {minutes: 5, url: 'https://first.example/'});
''')

    def test_what_they_typed_gets_half_an_hour(self):
        self.node(r'''
await call('browser_type');
minutes(29); await tidy.look(); assert.deepEqual(open(), ['first']);
first.goes();  // another page, so the text has gone somewhere
await tidy.look(); assert.deepEqual(open(), []);
''')
        for script, stays in (("interaction-replace-20270101T000000.000000Z-abcdef.js", True), ("fill.js", True),
                              ("interaction-20270101T000000.000000Z-abcdef.js", False)):
            with self.subTest(script=script):
                self.node(f"await call('browser_run_code_unsafe', {{filename: '/tmp/{script}'}}); minutes(6); await tidy.look();"
                          f"assert.deepEqual(open(), {['first'] if stays else []});")

    def test_a_listener_gets_half_an_hour_and_a_running_wait_any_time(self):
        listen = self.folder.parents[1] / "listen"
        listen.mkdir()
        (listen / "one.json").write_text(json.dumps({"listeners": {"inbox": {}}}), encoding="utf-8")
        self.node("minutes(29); await tidy.look(); assert.deepEqual(open(), ['first']); minutes(2); await tidy.look(); assert.deepEqual(open(), []);")
        (self.folder / f"agent-{os.getpid()}.json").write_text('{"doing": "listening"}', encoding="utf-8")
        self.node("minutes(600); await tidy.look(); assert.deepEqual(open(), ['first']);")
        (self.folder / f"agent-{os.getpid()}.json").rename(self.folder / "agent-99999999.json")
        self.node("minutes(600); await tidy.look(); assert.deepEqual(open(), [], 'that command was killed');")

    def test_nobody_loses_the_page_they_look_at(self):
        self.node(r'''
first.looked = true;
minutes(600); await tidy.look(); await tidy.done(); assert.deepEqual([open(), ended], [['first'], 0]);
first.looked = false;
await tidy.look(); assert.deepEqual([open(), ended], [[], 1]);
''')

    def test_a_tab_from_the_person_stays_theirs(self):
        self.node(r'''
await arrives('theirs');
await arrives('popup', {opener: first});
await call('browser_tabs', {does: () => arrives('second')});
await call('browser_run_code_unsafe', {filename: '/tmp/listen-20270101T000000.000000Z-abcdef.js', does: () => arrives('handed over during a wait')});
await tidy.done(); assert.deepEqual(open(), ['theirs', 'handed over during a wait']);
''')

    def test_three_tabs_and_never_the_one_with_text(self):
        self.node(r'''
await call('browser_type');
for (const name of ['second', 'third', 'fourth']) await call('browser_tabs', {does: async () => { backend.at = await arrives(name); }});
assert.deepEqual(open(), ['first', 'third', 'fourth']);
''')

    def test_a_fourth_tab_does_not_end_the_listening(self):
        listen = self.folder.parents[1] / "listen"
        listen.mkdir()
        (listen / "one.json").write_text(json.dumps({"listeners": {"inbox": {}}}), encoding="utf-8")
        self.node(r'''
for (const name of ['second', 'third', 'fourth']) await call('browser_tabs', {does: async () => { backend.at = await arrives(name); }});
assert.equal(open().length, 4);
''')

    def test_they_want_to_keep_it(self):
        (self.folder / "keep").write_text("{}", encoding="utf-8")
        self.node("await tidy.done(); assert.deepEqual(open(), ['first']);")

    def test_another_playwright_still_works(self):
        self.node("const events = []; assert.equal(instrument('else', {emit: name => events.push(name)}, folder), 'else'); assert.deepEqual(events, ['tidy_unavailable']);")


if __name__ == "__main__":
    unittest.main()
