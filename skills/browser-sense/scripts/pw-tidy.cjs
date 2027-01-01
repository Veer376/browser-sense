// Keeps the person's own Chrome clean. The agent's tabs close when it says that it is done (`pw close`),
// and by themselves when it has gone quiet, because agents forget and get stopped.
//
// What stays: a page that the person is looking at, and a tab that they handed to the agent. A tab that
// they drag out of the agent's group is theirs, and Playwright no longer knows it.
const fs = require('node:fs');
const path = require('node:path');

const MOST_TABS = 3;
const LONGER = 6;  // times as long, when something would be lost: typed text, or a listener
const TYPES = /^browser_(type|fill_form|press_key|press_sequentially|select_option|check|uncheck|file_upload|drop|start_video)$/;
const OUR_SCRIPT = /-\d{8}T\d{6}\.\d+Z-[0-9a-f]{6}\.js$/;  // written by pw.py; only `pw replace` types in one

const alive = pid => {
  if (!(pid > 0)) return false;
  try { process.kill(pid, 0); return true; } catch (error) { return error.code === 'EPERM'; }
};
const pause = ms => new Promise(done => setTimeout(done, ms));
const within = (ms, promise, otherwise) => Promise.race([promise.catch(() => otherwise), pause(ms).then(() => otherwise)]);

function createTidy(folder, quietMs, recorder) {
  const tabs = new Map();  // the agent's pages, the oldest first: whether something was typed there
  let backend, timer;
  let first = true;
  let running = 0;
  let acting = 0;  // the same without `pw listen next`, which runs all the time and opens nothing
  let last = Date.now();

  const file = name => path.join(folder, name);
  const read = name => {
    try { return JSON.parse(fs.readFileSync(name, 'utf8')); } catch { return null; }
  };
  const current = () => backend._context?.currentTab()?.page;
  // A command waits for the person or for the page right now: `pw listen next`, or `pw ask`.
  const waits = () => {
    let names = [];
    try { names = fs.readdirSync(folder); } catch {}
    return names.some(name => /^agent-\d+\.json$/.test(name) && alive(Number(name.match(/\d+/)[0])))
      || names.includes('ask.json') && alive(read(file('ask.json'))?.pid);
  };
  const listens = () => Object.keys(read(path.join(folder, '../../listen', `${path.basename(folder)}.json`))?.listeners || {}).length > 0;
  // While the agent acts, its page counts as looked at. Put it back to sleep first, and give Chrome a moment.
  const seen = async page => {
    globalThis.__pwWaker?.sleep();
    for (let left = 6; left; left--) {
      if (await within(1000, page.evaluate(() => document.visibilityState), 'hidden') !== 'visible') return false;
      await pause(200);
    }
    return true;
  };
  const close = page => within(2000, page.close());
  const closeUnseen = () => Promise.all([...tabs.keys()].map(async page => await seen(page) || close(page)));

  async function add(page) {
    const ours = first || acting > 0;
    first = false;
    if (!ours && !await within(1000, page.opener(), null)) return;
    tabs.set(page, false);
    page.on('close', () => tabs.delete(page));
    page.on('framenavigated', frame => { if (frame === page.mainFrame()) tabs.set(page, false); });
  }
  // Between two commands, because Playwright describes every tab at the end of one.
  async function trim() {
    if (tabs.size <= MOST_TABS || listens()) return;
    for (const [page, typed] of [...tabs]) {
      if (tabs.size <= MOST_TABS) return;
      if (!typed && page !== current() && !await seen(page)) await close(page);
    }
  }
  async function look() {
    if (running || waits()) last = Date.now();
    if (!running) await trim();
    const quiet = Date.now() - last;
    if (quiet < quietMs || quiet < quietMs * LONGER && (listens() || [...tabs.values()].includes(true))) return;
    const pages = [...tabs.keys()];
    if ((await Promise.all(pages.map(seen))).includes(true) || running || Date.now() - last < quiet) return;
    fs.writeFileSync(file('quiet.json'), JSON.stringify({minutes: Math.round(quiet / 60000), url: current()?.url()}), {mode: 0o600});
    clearInterval(timer);
    await Promise.all(pages.map(close));
    await tidy.end();
  }
  const tidy = {
    look,
    attend(ofBackend, context) {
      backend = ofBackend;
      context.pages().forEach(add);
      context.on('page', page => add(page).catch(() => {}));
      const {callTool} = backend;
      backend.callTool = async function(name, params, ...others) {
        const script = path.basename(params?.filename || '');
        const acts = script.startsWith('listen-') && OUR_SCRIPT.test(script) ? 0 : 1;
        running++;
        acting += acts;
        try {
          return await callTool.call(this, name, params, ...others);
        } finally {
          running--;
          acting -= acts;
          last = Date.now();
          const typed = TYPES.test(name) || /run_code/.test(name) && (!OUR_SCRIPT.test(script) || script.startsWith('interaction-replace-'));
          if (typed && tabs.has(current())) tabs.set(current(), true);
          if (!running) await trim();
        }
      };
      timer = setInterval(() => look().catch(() => recorder?.emit('tidy_failed')), Math.min(10000, quietMs / 4)).unref();
    },
    async done() {
      clearInterval(timer);
      if (!fs.existsSync(file('keep'))) await within(5000, closeUnseen());
    },
    end: async () => {},
  };
  return tidy;
}

function instrument(source, recorder, folder = process.env.PW_NOTES_DIR) {
  const patches = [
    ['await backend.initialize(mcpClientInfo);', anchor => `${anchor}\n  globalThis.__pwTidy.attend(backend, browserContext);`],
    ['if (method === "stop") {', anchor => `${anchor}\n          await globalThis.__pwTidy.done();`],
    ['await saveSessionFile(clientInfo, sessionConfig);\n  return socketPath;', anchor => `globalThis.__pwTidy.end = async () => {
    await deleteSessionFile(clientInfo, sessionConfig);
    gracefullyProcessExitDoNotHang(0);
  };
  ${anchor}`],
  ];
  // Without this the browser still works, and the tabs stay.
  if (!folder || patches.some(([anchor]) => source.split(anchor).length !== 2)) {
    recorder?.emit('tidy_unavailable');
    return source;
  }
  globalThis.__pwTidy = createTidy(folder, (Number(process.env.PW_QUIET_MINUTES) || 5) * 60000, recorder);
  return patches.reduce((text, [anchor, patch]) => text.replace(anchor, () => patch(anchor)), source);
}

module.exports = {createTidy, instrument};
