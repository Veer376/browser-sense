// Connects the light and the chat in the page (visual-system/guide.cjs) with the agent.
// It runs in Playwright CLI's background process, which lives as long as the browser.
//
// The mail between the two is a folder with one file per message, so a command that is
// stopped halfway loses nothing. `pw_notes.py` is its other side.
//   in-<time>-<id>.json   the person wrote this, and the agent has not read it yet
//   read-<time>-<id>.json the last few that it has read
//   out-<time>-<id>.json  the agent answered, and it is not on the screen yet
//   typing                the person is writing right now
//   agent-<pid>.json      a command is "listening", or "waiting" while the person writes
//   stopped.json          this command was stopped, because the person goes first
//   browser.json          the chat is on the screen: the id of this process
//   ask.json              one pending question, owned by the waiting command
//   answer-<id>.json      its first reply, shared across tabs
//   card.json             the agent's own buttons, next to something on one page
//   card-state.json       what became of that card: shown, or why it is not
//   tabs.json             the pages that are open, in the order of their tabs
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {guideSource} = require('./visual-system/guide.cjs');

const WORLD = 'browser-sense';
const BINDING = '__browserSenseGuide';
const LIMIT = 2000;
const PAUSE_MS = 8000;  // whoever has not typed for this long is not writing any more, as in pw_notes.py
const AWAY_MS = 180000;
const HEARTBEAT_MS = 60000;
const LOOK_MS = 1000;    // macOS does not report every change in a new folder
const TALK = 60;          // the open chat shows this many lines
// The chat introduces itself on the first page, until this person has used it once.
const KNOWN = folder => path.join(path.dirname(folder), '.known');

// How long the agent's words stay on the screen while the chat is folded away.
const readingTime = text => Math.min(45000, 9000 + text.length * 70);
const alive = pid => {
  try { process.kill(pid, 0); return true; } catch (error) { return error.code === 'EPERM'; }
};
// A page that is blocked, by an alert for example, must not hold up the agent.
const soon = promise => Promise.race([promise, new Promise(done => setTimeout(done, 600).unref())]);

// The keys that a call is about to press, so that the page can tell them from the person's.
// Playwright puts a character that is not on a keyboard, such as é, into the page without a key.
const keysOf = ({method, params = {}}, keyboard) => {
  if (/type$/i.test(method)) return (String(params.text).match(/[\x20-\x7e\r\n]/g) || []).map(key => /[\r\n]/.test(key) ? 'Enter' : key);
  if (/(press|down)$/i.test(method) && params.key) return params.key.match(/\+$|[^+]+/g).map(key => {
    // By its place on the keyboard, because Shift+a arrives as A.
    try { return keyboard._keyDescriptionForString(key).code; } catch { return key; }
  });
  return method === 'fill' && !params.value ? ['Delete'] : [];
};

function createGuide(folder, recorder) {
  const views = new Map();      // Playwright's page: its chat, and how to reach it
  let talk = [];                // what both sides said: {id, from, text, at, read, seen}
  let context;                  // the browser context that `pw listen` sees
  let commands = [];            // the agent-<pid>.json files: {name, pid, doing}
  let running = 0;
  let lastCommand = Date.now();
  let introduced = fs.existsSync(KNOWN(folder));
  let filming = false;          // a video is being recorded
  let typingSince = 0;
  let unread = 0;               // notes that the agent has not read yet
  let question = null;
  let card = null;              // the agent's own buttons: {id, name, parts, event, at, view, state, note}
  const acts = new Set();       // the calls of this command that have clicked or typed
  let Stop = Error;             // an error that Playwright passes on at once, and does not try again
  let watcher, timer, heartbeat, round;

  const file = name => path.join(folder, name);
  const write = (name, content) => {
    const temporary = file(`.${crypto.randomUUID()}.tmp`);
    fs.writeFileSync(temporary, JSON.stringify(content), {mode: 0o600});
    // Windows refuses this while somebody, or a virus scanner, reads the old file.
    for (let left = 25; ; left--) {
      try { return fs.renameSync(temporary, file(name)); } catch (error) {
        if (!left || !['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error;
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 20);
      }
    }
  };
  const remove = name => fs.rmSync(file(name), {force: true});
  const read = name => {
    try { return JSON.parse(fs.readFileSync(file(name), 'utf8')); } catch { return null; }
  };
  const quietly = action => {
    try { return action(); } catch { recorder?.emit('guide_failed'); }
  };

  const send = (view, message) => view.contextId
    ? view.client.send('Runtime.evaluate', {expression: `pwGuide(${JSON.stringify(message)})`, contextId: view.contextId})
      .then(answer => answer?.result?.value, () => {})
    : Promise.resolve();

  const mode = () => {
    const doing = commands.filter(command => alive(command.pid)).map(command => command.doing);
    if (doing.length) return doing.includes('waiting') ? 'waiting' : 'listening';
    return running || Date.now() - lastCommand < AWAY_MS ? 'working' : 'away';
  };
  const until = line => line.at + readingTime(line.text);
  // A chat that is folded away still shows what the agent has just said.
  const shownIn = view => (view.draft?.open ? talk : talk.filter(line => !line.seen && until(line) > Date.now()).slice(-3))
    .map(({id, from, text, read}) => ({id, from, text, read}));

  // Tells every page what changed, and comes back when something is about to.
  function refresh() {
    const now = Date.now();
    talk = talk.slice(-TALK);
    if ([...views.values()].some(view => view.draft?.open)) for (const line of talk) line.seen = true;
    const unseen = talk.filter(line => !line.seen).length;
    for (const view of views.values()) {
      const lines = shownIn(view);
      if (question) lines.push({...question, from: 'agent'});
      const wanted = {mode: mode(), talk: lines, unseen, card: cardIn(view)};
      const known = JSON.stringify(wanted);
      if (known === view.known) continue;
      view.known = known;
      send(view, wanted);
    }
    clearTimeout(timer);
    const next = [lastCommand + AWAY_MS, ...talk.filter(line => !line.seen).map(until)].filter(at => at > now);
    // A command that was killed cannot say that it stopped listening.
    if (commands.length) next.push(now + 5000);
    if (next.length) timer = setTimeout(refresh, Math.min(...next) - now + 20).unref();
  }

  function pending() {
    const ask = read('ask.json');
    if (!Number.isInteger(ask?.pid) || ask.pid <= 0 || !alive(ask.pid) || (ask.until != null && Date.now() >= ask.until)
        || fs.existsSync(file(`answer-${ask.id}.json`))) return null;
    return ask;
  }

  // Until it has found its place, every page waits for the card. The command shows it to one of them.
  const cardIn = view => card && (!card.page || card.page === view.page)
    ? {id: card.id, parts: card.parts, at: card.at, event: card.event, state: card.state} : null;
  const finishCard = state => {
    write('card-state.json', {id: card.id, state});
    card = null;
    refresh();
  };
  function readCard(names, waiting) {
    const now = names.includes('card.json') ? read('card.json') : null;
    if (!now) card = null;
    else if (now.id !== card?.id && read('card-state.json')?.id !== now.id)
      card = {...now, page: now.event ? null : card?.page, state: 'open', note: ''};
    else if (card?.note && card.state === 'sent' && !waiting.has(card.note)) card.state = 'read';
  }
  // The person has pressed one of the agent's buttons. It waits for the agent like a note.
  function pressed(view, {id, button, input, closed}) {
    if (card?.id !== id || card.page !== view.page || card.state !== 'open' || view.act || view.hidden) return;
    const label = card.parts.buttons[button] ?? null;
    const words = String(input).slice(0, LIMIT);
    if (!closed && label === null && !words) return;
    card.note = keep(view, label ?? words, closed ? {card: card.name, closed: true} : {card: card.name, button: label, input: words});
    card.state = 'sent';
    if (closed) finishCard('closed');
    look();
  }
  function placed(view, {id, state}) {
    if (card?.id !== id) return;
    if (state === 'shown') {
      card.page = view.page;
      write('card-state.json', {id, state});
      refresh();
    } else if (state !== 'gone' || card.page === view.page || !card.event) {
      // Once the agent has heard a press, it knows more about this place than we do.
      finishCard(state === 'gone' && card.state === 'read' ? 'over' : state);
    }
  }

  // Reads the folder again. It says all there is to know, so a missed event does no harm.
  function sort() {
    const names = fs.readdirSync(folder).sort();
    question = names.includes('ask.json') ? pending() : null;
    const waiting = new Set(names.map(name => /^in-\d+-(.+)\.json$/.exec(name)?.[1]).filter(Boolean));
    for (const line of talk) if (line.from === 'person') line.read = !waiting.has(line.id);
    for (const name of names.filter(name => /^out-\d+-.+\.json$/.test(name))) {
      const answer = read(name);
      remove(name);
      if (typeof answer?.text === 'string') talk.push({id: name, from: 'agent', text: answer.text, at: Date.now(), read: true, seen: false});
    }
    commands = names.map(name => /^agent-(\d+)\.json$/.exec(name)).filter(Boolean)
      .map(([name, pid]) => ({name, pid: Number(pid), doing: read(name)?.doing}));
    for (const {name, pid} of commands) if (!alive(pid)) remove(name);
    unread = waiting.size;
    readCard(names, waiting);
    if (context) context.__pwNote = unread > 0;
    refresh();
  }
  const look = () => quietly(sort);

  function typing(active) {
    if (!active) {
      typingSince = 0;
      remove('typing');
    } else if (Date.now() - typingSince > 700) {
      typingSince = Date.now();
      fs.writeFileSync(file('typing'), '', {mode: 0o600});
    }
  }

  const receive = (view, text) => {
    text = text.trim().slice(0, LIMIT);
    if (text) keep(view, text);
    look();
  };
  // Something from the person that waits until the agent reads it.
  function keep(view, text, more) {
    const id = crypto.randomUUID().slice(0, 8);
    const at = Date.now();
    // Which page, and not which number: the numbers change when a tab is closed before the agent reads this.
    const url = quietly(() => view.page.mainFrame().url().slice(0, LIMIT));
    write(`in-${at}-${id}.json`, {id, text, at, page: view.id, url, ...more});
    if (text) talk.push({id, from: 'person', text, at, read: false, seen: true});
    introduced = true;
    fs.writeFileSync(KNOWN(folder), '', {mode: 0o600});
    return id;
  }

  // Only code in our own world of the page can call this.
  function hear(view, {payload, executionContextId}) {
    const message = JSON.parse(payload);
    if (message.type === 'ready') {
      Object.assign(view, {contextId: executionContextId, hidden: filming, known: ''});
      if (!watcher) open();
      if (card?.page === view.page) finishCard(card.state === 'read' ? 'over' : 'gone');  // another page came
      send(view, {intro: !introduced, hidden: filming, act: view.act, must: true,
        draft: view.draft && {...view.draft, idle: Date.now() - view.last}});
      return refresh();
    }
    if (executionContextId !== view.contextId) return;
    if (message.type === 'send' || message.active) view.last = Date.now();
    if (message.type === 'introduced') introduced = true;
    else if (message.type === 'card') placed(view, message);
    else if (message.type === 'press') { typing(false); pressed(view, message); }
    else if (message.type === 'typing') typing(true);
    else if (message.type === 'send') {
      // Recheck at delivery: a different tab may already have answered or the waiter may have died.
      const ask = view.act || view.hidden ? null : pending();
      const chosen = message.choice != null;
      if (ask && ask.id === (chosen ? message.question : view.draft?.about)) {
        const text = chosen ? ask.choices[message.choice] : String(message.text).trim().slice(0, LIMIT);
        if (!text) return;
        write(`answer-${ask.id}.json`, {text});
        const at = Date.now();
        talk.push({id: ask.id, from: 'agent', text: ask.text, at, seen: true, read: true},
          {id: crypto.randomUUID(), from: 'person', text, at, seen: true, read: true});
        typing(false);
        look();
      } else if (!chosen) receive(view, String(message.text));
    } else if (message.type === 'draft') {
      // What they began to write before the question came is a note, and no answer to it.
      const about = view.draft?.text ? view.draft.about : question?.id;
      view.draft = {text: String(message.text).slice(0, LIMIT), open: !!message.open, focused: !!message.focused, about};
      if (view.act === 'keys' && !view.announces && inChat(view)) {
        view.announces = true;
        send(view, {left: view.left});
      }
      if (message.active) typing(true);
      else if (!view.draft.open || !view.draft.text && typingSince) typing(false);
      refresh();
    }
  }

  // Only while the chat is on the screen: `leave` and `pw close` clear the folder away.
  const count = () => quietly(() => {
    if (fs.existsSync(file('browser.json'))) write('tabs.json', {order: [...views.values()].map(view => view.id)});
  });

  function open() {
    fs.mkdirSync(folder, {recursive: true, mode: 0o700});
    ['typing', 'card.json', 'card-state.json'].forEach(remove);
    write('browser.json', {pid: process.pid});
    count();
    watcher = fs.watch(folder, look);
    watcher.on('error', () => {});
    round = setInterval(look, LOOK_MS).unref();
    heartbeat = setInterval(() => { for (const view of views.values()) send(view, {}); }, HEARTBEAT_MS).unref();
    look();
  }

  // A long or slow text takes a while, and the person may write at the same time. While they are in
  // the chat, the page hears of each key of the agent right before it comes. All others are theirs.
  // With pauses between the keys it always does: by the time this process knows that somebody has
  // opened the chat, they have written the first letters.
  const inChat = view => !!view.draft?.open && view.draft.focused;

  // The person goes first. Right before each click and key of the agent, this looks whether they
  // are writing or have written something, and then it ends the agent's command.
  const stop = call => {
    acts.delete(call);
    quietly(() => fs.existsSync(file('stopped.json')) || write('stopped.json', {acted: acts.size}));
    throw new Stop('The person is writing to you in the page.');
  };
  // The page has the last word: it knows a key before this process does. If nobody is writing,
  // it gives the focus back to the agent for this one step.
  async function act(view, kind, {call, at, must, keys, slowly} = {}) {
    if (unread) look();  // somebody may have read them a moment ago
    if (!must && (unread || Date.now() - typingSince < PAUSE_MS)) stop(call);
    if (call) acts.add(call);
    if (!view) return;
    const before = view.act;
    Object.assign(view, {act: kind, call, left: keys?.length, announces: slowly || inChat(view)});
    if (await soon(send(view, {act: kind, at, must, keys, left: view.announces ? view.left : undefined})) !== 'writing') return;
    view.act = before;
    stop(call);
  }
  const rest = (view, kind = '') => {
    if (view.act !== kind) send(view, {act: view.act = kind, must: true});
  };
  const listener = {
    // Playwright calls this before every click and key, and before it looks what is under the cursor.
    onBeforeInputAction: ({metadata}, {attribution: {page}}, at) => act(views.get(page),
      /^(keyboard|fill|press|type)/.test(metadata.method) ? 'keys' : 'mouse',
      // A mouse button or a key that is down has to come up again.
      {call: metadata.id, at, keys: keysOf(metadata, page.keyboard), slowly: metadata.params?.delay > 0,
        must: page.mouse._buttons.size + page.keyboard._pressedKeys.size > 0}),
    onAfterCall: ({metadata}, {attribution: {page}}) => {
      const view = views.get(page);
      if (view?.call === metadata.id) rest(view, view.script ? 'script' : '');
    },
  };
  const hide = view => {
    if (view.hidden) return Promise.resolve();
    view.hidden = true;
    return soon(send(view, {hidden: true}));
  };

  return {
    // Playwright prepares a new page, and none of the page's own code has run yet.
    async install(frameSession) {
      try {
        const page = frameSession._page;
        const client = frameSession._client;
        const id = views.get(page)?.id || crypto.randomUUID().slice(0, 8);
        const view = {id, page, client, contextId: 0, draft: null, last: 0, act: '', script: false, hidden: false, known: ''};
        views.set(page, view);
        count();
        page.on('close', () => {
          if (card?.page === page) quietly(() => finishCard(card.state === 'read' ? 'over' : 'gone'));
          views.delete(page);
          count();
        });
        const server = page.browserContext;
        if (!server.__pwGuide) {
          server.__pwGuide = true;
          server.instrumentation.addListener(listener, server);
        }
        const {down} = page.keyboard;
        page.keyboard.down = async function(...args) {
          view.left -= 1;
          if (view.act === 'keys' && view.announces) await soon(send(view, {left: view.left}));
          return down.apply(this, args);
        };
        const others = frameSession._onBindingCalled;
        frameSession._onBindingCalled = event => event.name === BINDING
          ? quietly(() => hear(view, event)) : others.call(frameSession, event);
        // Pictures of the page show the page. The chat comes back when the command is done.
        const prepare = page.screenshotter._preparePageForScreenshot;
        page.screenshotter._preparePageForScreenshot = async function(...args) {
          await hide(view);
          return prepare.apply(this, args);
        };
        await Promise.all([
          client.send('Runtime.addBinding', {name: BINDING, executionContextName: WORLD}),
          client.send('Page.addScriptToEvaluateOnNewDocument', {
            source: guideSource({limit: LIMIT, binding: BINDING, pause: PAUSE_MS}), worldName: WORLD, runImmediately: true,
          }),
        ]);
      } catch {
        recorder?.emit('guide_unavailable');
      }
    },
    attend(backend, browserContext, FinalError) {
      context = browserContext;
      Stop = FinalError || Error;
      const callTool = backend.callTool;
      backend.callTool = async function(name, params, ...others) {
        running++;
        lastCommand = Date.now();
        acts.clear();
        if (name === 'browser_start_video') filming = true;
        look();
        if (filming) await Promise.all([...views.values()].map(hide));
        // These scripts look for themselves what is under the cursor.
        const script = path.basename(params?.filename || '').startsWith('interaction-');
        let result;
        try {
          if (script) await Promise.all([...views.values()].map(view => act(Object.assign(view, {script}), 'script')));
          return result = await callTool.call(this, name, params, ...others);
        } catch (error) {
          if (!script || !(error instanceof Stop)) throw error;
          return result = {isError: true, content: [{type: 'text', text: `### Error\n${error}`}]};
        } finally {
          running--;
          lastCommand = Date.now();
          if (name === 'browser_stop_video' || name === 'browser_start_video' && (!result || result.isError)) filming = false;
          for (const view of views.values()) {
            view.script = false;
            rest(view);
            if (view.hidden && !filming) send(view, {hidden: view.hidden = false});
          }
          look();
        }
      };
    },
    // The agent closes its session. In the person's own Chrome the pages stay, so the light has to go.
    async leave() {
      watcher?.close();
      clearTimeout(timer);
      clearInterval(heartbeat);
      clearInterval(round);
      quietly(() => ['browser.json', 'tabs.json', 'typing', 'card.json', 'card-state.json'].forEach(remove));
      await soon(Promise.all([...views.values()].map(view => send(view, {gone: true}))));
    },
    views,
  };
}

// The chat is a courtesy. If it cannot be added, the browser must still work.
function instrument(source, recorder, folder = process.env.PW_NOTES_DIR) {
  const patches = [
    ['promises2.push(this._client.send("Runtime.runIfWaitingForDebugger"));',
      anchor => `if (this._isMainFrame() && !this._page.isStorageStatePage) promises2.push(globalThis.__pwGuide.install(this));\n        ${anchor}`],
    ['const backend = new BrowserBackend(contextConfig, browserContext, browserTools);',
      anchor => `${anchor}\n  globalThis.__pwGuide.attend(backend, browserContext, NonRecoverableDOMError);`],
    ['if (method === "stop") {', anchor => `${anchor}\n          await globalThis.__pwGuide.leave();`],
  ];
  if (!folder || patches.some(([anchor]) => source.split(anchor).length !== 2)) {
    recorder?.emit('guide_unavailable');
    return source;
  }
  globalThis.__pwGuide = createGuide(folder, recorder);
  return patches.reduce((text, [anchor, patch]) => text.replace(anchor, () => patch(anchor)), source);
}

module.exports = {createGuide, instrument, readingTime};
