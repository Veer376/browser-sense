// The cursor in a real Chrome, on its own, without the adapter.
// PW_TEST_PLAYWRIGHT_MODULE=/path/to/playwright-core node tests/visual_system_browser.cjs
const assert = require('node:assert/strict');
const path = require('node:path');
const playwright = require(process.env.PW_TEST_PLAYWRIGHT_MODULE || 'playwright');
const base = path.join(__dirname, '../skills/browser-sense/scripts/visual-system');
const {shape, createCursor} = require(path.join(base, 'cursor.cjs'));
const {motion} = require(path.join(base, 'motion.cjs'));
const {attachCursor} = require(path.join(base, 'behaviour.cjs'));

async function run() {
  const browser = await playwright.chromium.launch({channel: 'chrome', headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 600, height: 400}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    // A strict page: it forbids innerHTML, like many large sites.
    await page.route('http://strict.test/', route => route.fulfill({contentType: 'text/html',
      headers: {'Content-Security-Policy': "require-trusted-types-for 'script'"}, body: '<!doctype html><body>'}));
    await page.goto('http://strict.test/');
    await page.evaluate(`(() => {
      const host = document.createElement('div');
      const root = host.attachShadow({mode: 'closed'});
      const style = document.createElement('style');
      style.textContent = ${JSON.stringify(motion('x-pw-action-cursor'))};
      const cursor = document.createElement('x-pw-action-cursor');
      cursor.style.cssText = 'position:fixed;left:50px;top:50px;width:25px;height:25px;visibility:hidden';
      cursor.append((${createCursor})(document, ${JSON.stringify(shape)}));
      root.append(style, cursor);
      document.body.append(host);
      window.cursor = cursor;
      window.controller = (${attachCursor})(cursor, document, window);
      window.command = (phase, kind, more) => window.dispatchEvent(new CustomEvent('pw-cursor', {detail: {phase, kind, ...more}}));
    })()`);
    const look = () => page.evaluate(() => ({
      ...window.controller.state(),
      parts: window.cursor.children.length,
      moves: getComputedStyle(window.cursor.querySelector('svg')).animationName,
      light: getComputedStyle(window.cursor.querySelector('.light')).animationName,
    }));
    const tell = (...detail) => page.evaluate(([phase, kind, more]) => window.command(phase, kind, more), detail);
    const pointAt = (x, y, method) => page.evaluate(([x, y, method]) => {
      window.cursor.style.visibility = 'visible';
      window.controller.pointer(x, y, method);
    }, [x, y, method]);
    const reaches = async (state, within = 20000) => {
      const deadline = Date.now() + within;
      let seen;
      do { seen = await look(); if (seen.state === state) return seen; await page.waitForTimeout(25); } while (Date.now() < deadline);
      assert.fail(`expected ${state}, still ${seen.state}`);
    };

    // One arrow, with nothing attached to it.
    assert.equal((await look()).parts, 1);
    assert.equal(await page.evaluate(() => window.cursor.textContent), '');

    // A click: light runs through it. Then it hovers.
    await pointAt(100, 100, 'click');
    let seen = await reaches('click');
    assert.deepEqual([seen.moves, seen.light], ['pw-press', 'pw-light']);
    assert.equal((await reaches('rest')).moves, 'pw-hover');

    // Another place: it leans, then presses. A hover only shimmers.
    await pointAt(400, 120, 'click');
    assert.equal((await look()).moves, 'pw-lean');
    await reaches('click');
    await pointAt(100, 300, 'hover');
    seen = await reaches('shine');
    assert.deepEqual([seen.moves, seen.light], ['none', 'pw-light']);
    await reaches('rest');

    // A command that fails wags the tail, also when the click never happened.
    await tell('begin', 'work');
    assert.equal((await look()).light, 'pw-light');
    await tell('finish', '', {ok: false});
    assert.equal((await look()).moves, 'pw-wag');
    await reaches('rest');

    // Listening goes on while its own polling starts and stops, and ends when it hears something.
    await tell('begin', 'listen', {ms: 5000});
    seen = await look();
    assert.deepEqual([seen.moves, seen.light], ['pw-hover', 'pw-light']);
    const breath = () => page.evaluate(() => window.cursor.querySelector('svg').getAnimations()[0]?.currentTime);
    const before = await breath();
    await tell('begin', 'work');
    await tell('finish', 'work', {ok: true});
    await tell('begin', 'listen', {ms: 5000});
    assert.equal((await look()).state, 'listen');
    assert.ok(await breath() >= before, 'the next round of listening does not start the breath again');
    await tell('finish', 'listen');
    assert.equal((await look()).moves, 'pw-hop');
    await reaches('rest');
    await tell('begin', 'listen', {ms: 300});
    await reaches('listen');
    await reaches('rest');

    // Every movement ends, so a waiting cursor costs nothing.
    assert.equal(await page.evaluate(states => {
      const element = window.cursor;
      return states.every(state => {
        element.dataset.pwState = state;
        return [element, ...element.querySelectorAll('*')].flatMap(node => node.getAnimations())
          .every(animation => animation.effect.getComputedTiming().endTime < 9000);
      });
    }, ['rest', 'listen', 'work', 'click', 'glide', 'shine', 'heard', 'error']), true);

    // Screenshots are taken without it.
    await tell('begin', 'screenshot');
    assert.equal((await look()).visible, false);
    await tell('finish', 'screenshot', {ok: true});
    assert.equal((await look()).visible, true);

    await page.emulateMedia({reducedMotion: 'reduce'});
    await pointAt(200, 200, 'click');
    await page.waitForTimeout(450);
    seen = await look();
    assert.deepEqual([seen.moves, seen.light], ['none', 'none']);
    assert.deepEqual(errors, []);
    console.log('PASS: the cursor');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
