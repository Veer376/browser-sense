// Stand-ins for the tests of "your own Chrome", over a throwaway headless Chrome:
//   node own_chrome.cjs extension <port> <connect url>   Microsoft's Playwright Extension: lends one tab to Playwright
//   node own_chrome.cjs person <port> <steps.js> [url]   the person at that tab, or at the one with this in its address (see person.js)
const fs = require('node:fs');

// While this file exists, the person has not switched on "Allow access to file URLs" for the extension.
const filesOff = fs.existsSync(process.env.OWN_CHROME_FILES_OFF || '') && process.env.OWN_CHROME_FILES_OFF;

// A connection to Chrome's developer tools.
async function connect(port) {
  const {webSocketDebuggerUrl} = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
  const socket = new WebSocket(webSocketDebuggerUrl);
  await new Promise((done, failed) => { socket.onopen = done; socket.onerror = failed; });
  const waiting = new Map();
  const chrome = {
    socket,
    onEvent: () => {},
    send: (method, params = {}, sessionId) => new Promise((done, failed) => {
      const id = waiting.size + 1;
      waiting.set(id, {done, failed});
      socket.send(JSON.stringify({id, method, params, sessionId}));
    }),
    close: () => socket.close(),
  };
  socket.onmessage = ({data}) => {
    const {id, result, error, method, params, sessionId} = JSON.parse(data);
    if (!id) return chrome.onEvent(method, params, sessionId);
    if (error) waiting.get(id).failed(Error(error.message));
    else waiting.get(id).done(result);
  };
  return chrome;
}

async function extension(port, address) {
  const chrome = await connect(port);
  chrome.socket.onclose = () => process.exit(0);  // an extension ends together with its Chrome
  const asked = new URL(address).searchParams;
  const behind = asked.get('background') === 'true';
  const relay = new WebSocket(asked.get('mcpRelayUrl'));
  await new Promise((done, failed) => { relay.onopen = done; relay.onerror = failed; });
  const tabs = [];  // {targetId, sessionId, children}; a tab's number is its place here
  const tell = (method, ...params) => relay.readyState === WebSocket.OPEN && relay.send(JSON.stringify({method, params}));
  const lend = targetId => tabs.push({targetId, children: new Set()}) - 1;
  const chromeApi = {
    'chrome.debugger.attach': async ({tabId}) => {
      const {sessionId} = await chrome.send('Target.attachToTarget', {targetId: tabs[tabId].targetId, flatten: true});
      tabs[tabId].sessionId = sessionId;
    },
    'chrome.debugger.sendCommand': ({tabId, sessionId}, method, params) => {
      // Whose click on an upload button opens the window with the files: nobody's while Playwright catches it.
      if (filesOff && method === 'Page.setInterceptFileChooserDialog') fs.writeFileSync(`${filesOff}.window`, params.enabled ? 'caught' : 'opens');
      if (filesOff && method === 'DOM.setFileInputFiles') throw Error('{"code":-32000,"message":"Not allowed"}');  // Chrome's own words
      return chrome.send(method, params, sessionId || tabs[tabId].sessionId);
    },
    'chrome.tabs.create': async ({url}) => ({id: lend((await chrome.send('Target.createTarget', {url: url || 'about:blank', background: behind})).targetId)}),
    'chrome.tabs.remove': ([tabId]) => chrome.send('Target.closeTarget', {targetId: tabs[tabId].targetId}),
  };
  chrome.onEvent = (method, params, sessionId) => {
    if (method === 'Target.targetCreated' && !sessionId) {
      const {targetId, type, openerId} = params.targetInfo;
      if (type === 'page' && tabs.some(tab => tab.targetId === openerId) && !tabs.some(tab => tab.targetId === targetId))
        tell('chrome.tabs.onCreated', {id: lend(targetId)});
      return;
    }
    if (method === 'Target.targetDestroyed' && !sessionId)
      return tell('chrome.tabs.onRemoved', tabs.findIndex(tab => tab.targetId === params.targetId), {});
    const tabId = tabs.findIndex(tab => tab.sessionId === sessionId || tab.children.has(sessionId));
    if (tabId < 0) return;
    if (method === 'Target.attachedToTarget') tabs[tabId].children.add(params.sessionId);
    tell('chrome.debugger.onEvent', {tabId, sessionId: tabs[tabId].sessionId === sessionId ? undefined : sessionId}, method, params);
  };
  relay.onmessage = async ({data}) => {
    const {id, method, params} = JSON.parse(data);
    try {
      relay.send(JSON.stringify({id, result: await chromeApi[method](...params) || {}}));
    } catch (error) {
      relay.send(JSON.stringify({id, error: error.message}));
    }
  };
  relay.onclose = () => process.exit(0);  // Chrome lets go of the tabs, and they stay open
  if (filesOff) setInterval(() => fs.existsSync(filesOff) || process.exit(0), 100);  // the switch starts the extension again
  await chrome.send('Target.setDiscoverTargets', {discover: true});
  const {targetInfos} = await chrome.send('Target.getTargets');
  const {targetId} = behind ? await chrome.send('Target.createTarget', {url: 'about:blank', background: true}) : targetInfos.find(target => target.type === 'page');
  if (!behind) await chrome.send('Target.activateTarget', {targetId});  // the extension brings it to the front
  tell('chrome.tabs.onCreated', {id: lend(targetId)});
  tell('extension.initialized');
}

async function person(port, steps, where = '') {
  const chrome = await connect(port);
  const {targetInfos} = await chrome.send('Target.getTargets');
  const {sessionId} = await chrome.send('Target.attachToTarget', {targetId: targetInfos.find(target => target.type === 'page' && target.url.includes(where)).targetId, flatten: true});
  const cdp = {send: (method, params) => chrome.send(method, params, sessionId)};
  const page = {
    context: () => ({newCDPSession: async () => cdp}),
    waitForTimeout: ms => new Promise(done => setTimeout(done, ms)),
    evaluate: async code => (await cdp.send('Runtime.evaluate', {expression: `(${code})()`, returnByValue: true, awaitPromise: true})).result.value,
  };
  const result = await eval(`(${fs.readFileSync(steps, 'utf8')})`)(page);
  console.log(JSON.stringify(result ?? null));
  chrome.close();
}

const [who, port, what, where] = process.argv.slice(2);
({extension, person})[who](port, what, where).catch(error => { console.error(error); process.exit(1); });
