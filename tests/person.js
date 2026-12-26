// A person at the keyboard, for the tests: real mouse and key events through a connection of
// their own, so the browser's background process does not take them for the agent's.
const cdp = await page.context().newCDPSession(page);
const wait = ms => page.waitForTimeout(ms);
const press = async (key, text = '') => {
  const event = {key, windowsVirtualKeyCode: {Enter: 13, Escape: 27, Backspace: 8}[key]};
  await cdp.send('Input.dispatchKeyEvent', {type: 'keyDown', text: key === 'Enter' ? '\r' : text, ...event});
  await cdp.send('Input.dispatchKeyEvent', {type: 'keyUp', ...event});
};
const write = async (text, pause = 0) => { for (const char of text) { await press(char, char); if (pause) await wait(pause); } };
const mouse = (type, x, y) =>
  cdp.send('Input.dispatchMouseEvent', {type, x, y, button: type === 'mouseMoved' ? 'none' : 'left', clickCount: 1});
const click = async (x, y) => {
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) await mouse(type, x, y);
};
// The chat is closed to the page. The developer tools can still look into it.
const className = node => { const i = (node.attributes || []).indexOf('class'); return i < 0 ? '' : node.attributes[i + 1]; };
const inside = node => [...(node.children || []), ...(node.shadowRoots || []), ...(node.contentDocument ? [node.contentDocument] : [])];
const find = (node, test) => test(node) ? node : inside(node).reduce((found, child) => found || find(child, test), null);
const text = node => node.nodeType === 3 ? node.nodeValue : inside(node).map(text).join('');
const box = async () => find((await cdp.send('DOM.getDocument', {depth: -1, pierce: true})).root, node => node.nodeName === 'X-PW-GUIDE');
const part = async test => find(await box(), test);
const middle = async test => {
  const {model} = await cdp.send('DOM.getBoxModel', {backendNodeId: (await part(test)).backendNodeId});
  return [(model.content[0] + model.content[4]) / 2, (model.content[1] + model.content[5]) / 2];
};
const field = async does => {
  const {object} = await cdp.send('DOM.resolveNode', {backendNodeId: (await part(node => node.nodeName === 'TEXTAREA')).backendNodeId});
  return (await cdp.send('Runtime.callFunctionOn', {objectId: object.objectId, functionDeclaration: `function() { return ${does} }`})).result.value;
};
const typed = () => field('this.value');
const select = () => field('this.select()');
const look = async () => {
  const host = await box();
  if (!host) return null;
  const all = host.shadowRoots[0].children[0];
  const is = className(all).split(' ').filter(Boolean).sort();
  if (is.includes('mute')) return {is};
  return {
    is,
    says: text(find(all, node => className(node) === 'short')),
    unseen: text(find(all, node => node.nodeName === 'B')),
    talk: find(all, node => className(node) === 'talk').children?.map(line => [className(line), text(line)]) || [],
    typed: await typed(),
    hidden: /opacity:\s*0/.test(host.attributes.join(' ')),
    focused: await page.evaluate(() => document.activeElement.nodeName),
  };
};
// The introduction folds itself away after some seconds. Whoever clicks right then hits the page behind
// it, sees that no chat has opened, and clicks again.
const openBox = async () => {
  for (let i = 0; i < 50 && !await box(); i++) await wait(100);
  for (let i = 0; i < 5; i++) {
    const open = (await look()).is.some(name => name === 'open' || name === 'intro');
    const place = await middle(node => open ? node.nodeName === 'TEXTAREA' : className(node) === 'button').catch(() => null);
    if (place) await click(...place);
    if ((await look()).is.includes('open')) return;
    await wait(300);
  }
  throw new Error('The chat did not open.');
};
