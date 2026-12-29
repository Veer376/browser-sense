// The light around a page that an agent controls, and the chat where the person writes to it.
// `attachGuide` runs inside web pages, in a JavaScript world of its own. A page can see that
// something is there. It cannot read the chat, write in it or press Send: the chat is a document
// of its own, in a frame that the page has no way to reach.
const {shape, createCursor} = require('./cursor.cjs');

const CSS = `
:host{all:initial}
*{box-sizing:border-box;margin:0;padding:0;border:0;background:none}
.light,.flare{position:absolute;inset:0}
.light{box-shadow:inset 0 0 3px 1px rgb(255 178 38/.95),inset 0 0 12px 1px rgb(255 170 28/.5),inset 12px 12px 44px -10px rgb(255 226 128/.8),inset -12px -12px 44px -10px rgb(255 138 0/.62);animation:in .9s ease-out both;transition:opacity 1.2s}
.away .light{opacity:.45}
.flare{box-shadow:inset 0 0 6px 2px rgb(255 236 170/.95),inset 0 0 34px 4px rgb(255 196 64/.75),inset 0 0 96px 0 rgb(255 178 38/.5);opacity:0}
.flare.on{animation:flare 1.15s ease-out}
iframe{position:absolute;right:0;bottom:0;width:min(372px,100%);height:0;max-height:min(560px,66%);color-scheme:light;pointer-events:none}
.open .corner,.intro .corner,.speaks .corner{pointer-events:auto}
.beside{right:auto;bottom:auto;width:320px;max-width:100%;max-height:none;visibility:hidden}
.beside.on{visibility:visible;pointer-events:auto}
.button{position:absolute;right:16px;bottom:16px;width:48px;height:48px;display:grid;place-items:center;border-radius:50% 50% 14px 50%;background:#111214;box-shadow:0 0 0 1px rgb(255 255 255/.14),0 5px 20px rgb(74 34 0/.34),0 0 24px rgb(255 176 32/.6);pointer-events:auto;cursor:pointer;outline:none;animation:pop .34s cubic-bezier(.3,1.5,.5,1) both;transition:box-shadow .2s}
.button:hover,.button:focus-visible{box-shadow:0 0 0 1.5px #ffd95a,0 5px 20px rgb(74 34 0/.34),0 0 30px 3px rgb(255 190 50/.8)}
.open .button,.intro .button,.mute .button,.mute iframe{display:none}
.button svg{width:23px;height:23px;margin:2px 0 0 2px}
.button .rim{display:none}
.button .ink{fill:#fff}
.button b{position:absolute;top:-4px;right:-4px;min-width:20px;height:20px;padding:0 5px;border-radius:10px;background:#ffd95a;color:#111214;font:700 12px/20px system-ui,-apple-system,sans-serif;text-align:center;box-shadow:0 0 0 2px #111214}
.button b:empty{display:none}
@keyframes in{from{opacity:0}}
@keyframes pop{from{opacity:0;transform:scale(.4)}}
@keyframes flare{0%{opacity:0}22%{opacity:.85}100%{opacity:0}}
@media(prefers-reduced-motion:reduce){*{animation-duration:.01s!important;transition:none!important}.flare.on{animation:none}}
@media print{:host{display:none!important}}
`;

const CHAT_CSS = `
:root{color-scheme:light}
*{box-sizing:border-box;margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;text-align:left}
.chat{position:fixed;inset:0;display:flex;flex-direction:column;justify-content:flex-end;padding:0 16px 74px;font:500 14px/1.45 system-ui,-apple-system,sans-serif;color:#fff;-webkit-font-smoothing:antialiased;direction:ltr;cursor:default}
.chat.open,.chat.intro,.chat.melts{padding-bottom:16px}
.past{min-height:0;margin:0 -16px -18px;padding:18px 16px 28px;display:flex;flex-direction:column-reverse;overflow-y:auto;overscroll-behavior:contain;scrollbar-width:none;-webkit-mask-image:linear-gradient(#0000,#000 18px)}
.talk{list-style:none;display:flex;flex-direction:column;gap:6px}
.talk li{max-width:88%;padding:8px 13px;border-radius:16px;overflow-wrap:anywhere;white-space:pre-wrap;box-shadow:0 0 0 1px rgb(255 255 255/.1),0 5px 16px rgb(0 0 0/.22);animation:rise .32s cubic-bezier(.2,.8,.3,1) both;cursor:text}
.talk .agent{align-self:flex-end;background:#ffd95a;box-shadow:0 0 0 1px rgb(17 18 20/.18),0 5px 16px rgb(0 0 0/.22);color:#111214;border-bottom-right-radius:5px;cursor:pointer}
.open .talk .agent,.intro .talk .agent,.melts .talk .agent{align-self:flex-start;border-bottom-right-radius:16px;border-bottom-left-radius:5px;cursor:text}
.talk .person{align-self:flex-end;display:flex;align-items:flex-end;gap:9px;padding-right:10px;background:#111214;border-bottom-right-radius:5px}
.choice{display:block;margin-top:6px;max-width:100%;padding:6px 12px;border-radius:12px;background:#111214;color:white;cursor:pointer;font:inherit;overflow-wrap:anywhere}
.choice:hover,.choice:focus-visible{outline:2px solid #111214;outline-offset:1px}
.tick{flex:none;width:17px;height:15px;color:rgb(255 255 255/.5);transition:color .3s}
.tick path+path{stroke-dasharray:14;stroke-dashoffset:14;transition:stroke-dashoffset .3s .1s}
.read .tick{color:#ffd95a}
.read .tick path+path{stroke-dashoffset:0}
.tick svg,.fold svg{display:block;width:100%;height:100%;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.talk .leaves{animation:leave .26s ease-in both}
.card{position:relative;z-index:1;flex:none;display:none;padding:5px 6px 6px 16px;border-radius:18px;background:#111214;box-shadow:0 0 0 1px rgb(255 255 255/.1),0 5px 20px rgb(74 34 0/.26),0 0 18px rgb(255 176 32/.34)}
.open .card,.intro .card{display:block;transform-origin:92% 100%;animation:rise .26s cubic-bezier(.2,.8,.3,1)}
.melts .card{display:block;transform-origin:calc(100% - 24px) calc(100% - 24px);animation:melt .26s cubic-bezier(.5,0,.9,.6) both}
.state{display:flex;align-items:center;gap:7px;height:28px;font-size:12px;color:rgb(255 255 255/.6)}
.state i{width:6px;height:6px;border-radius:50%;background:#ffb020;flex:none}
.listening .state i,.waiting .state i{background:#ffd95a;box-shadow:0 0 8px 1px #ffb020}
.away .state i{background:rgb(255 255 255/.34)}
.long,.intro .short{display:none}
.intro .long{display:inline}
.fold{margin-left:auto;width:36px;height:26px;padding:5px 10px;border-radius:9px;color:rgb(255 255 255/.55);cursor:pointer;transition:background .2s,color .2s}
.fold:hover,.fold:focus-visible{background:rgb(255 255 255/.12);color:#fff}
.line{display:flex;align-items:flex-end;gap:8px}
textarea{flex:1;min-width:0;resize:none;outline:none;padding:7px 0;height:36px;max-height:132px;font-size:15px;line-height:22px;overflow-y:auto;scrollbar-width:none;caret-color:#ffd95a;cursor:text}
textarea::placeholder{color:rgb(255 255 255/.5)}
.send{flex:none;width:36px;height:36px;border-radius:12px;display:grid;place-items:center;background:rgb(255 255 255/.09);cursor:pointer;transition:background .2s}
.send svg{width:19px;height:19px;transform:rotate(90deg)}
.send .rim{display:none}
.send .ink{fill:rgb(255 255 255/.5);transition:fill .2s}
.full .send{background:#ffd95a}
.full .send .ink{fill:#111214}
button{outline:none}
.send:focus-visible{box-shadow:0 0 0 2px #ffd95a}
@keyframes rise{from{opacity:0;transform:translateY(12px) scale(.97)}}
@keyframes melt{to{opacity:0;transform:scale(.14)}}
@keyframes leave{to{opacity:0;transform:translateY(6px)}}
@media(prefers-reduced-motion:reduce){*{animation-duration:.01s!important;transition:none!important}}
`;

// The card with the agent's own buttons, next to something on the page. Its parts are ready-made, so
// an agent only names them, and what it writes is always text. It is as large as the text it belongs to:
// one em is the size of that text, and the numbers here are pixels next to a text of 14.
const em = pixels => `${+(pixels / 14).toFixed(3)}em`;
const CARD_CSS = `
@property --turn{syntax:'<angle>';inherits:true;initial-value:0deg}
:root{color-scheme:dark}
*{box-sizing:border-box;margin:0;padding:0;border:0;background:none;color:inherit;font:inherit;text-align:left}
.card{position:relative;isolation:isolate;margin:14px;padding:${em(12)} ${em(13)} ${em(13)};font:500 1em/1.45 system-ui,-apple-system,sans-serif;color:#fff;-webkit-font-smoothing:antialiased;animation:rise .34s cubic-bezier(.2,.8,.3,1) both}
.card::after{content:"";position:absolute;z-index:-1;inset:0;border-radius:${em(16)};background:#111214}
.card::before{content:"";position:absolute;z-index:-2;inset:-2px;border-radius:${em(18)};filter:drop-shadow(0 0 7px rgb(255 150 24/.6));background:conic-gradient(from var(--turn),#ff8a00,#ffb020 12%,#ffd95a 24%,#fffbe8 33%,#ffd95a 42%,#ffb020 58%,#ff9f1c 74%,#ffd95a 88%,#ff8a00)}
.who{display:flex;align-items:center;gap:${em(6)};height:${em(20)};margin-bottom:${em(5)};color:rgb(255 255 255/.66)}
.who span{font-size:${em(12)}}
.who>svg{width:${em(13)};height:${em(13)};flex:none}
.who .rim{display:none}
.who .ink{fill:#ffd95a}
.close{margin:0 ${em(-6)} 0 auto;width:${em(26)};height:${em(20)};padding:${em(4)} ${em(7)};border-radius:${em(7)};cursor:pointer}
.close svg{display:block;width:100%;height:100%;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round}
.close:hover,.close:focus-visible{background:rgb(255 255 255/.14);color:#fff}
p{margin-bottom:${em(10)};overflow-wrap:anywhere;white-space:pre-wrap}
.card>:last-child{margin-bottom:0}
.buttons{display:flex;flex-wrap:wrap;gap:${em(6)};margin-bottom:${em(8)}}
.press{max-width:100%;padding:${em(6)} ${em(12)};border-radius:${em(10)};background:rgb(255 255 255/.14);font-weight:600;overflow-wrap:anywhere;cursor:pointer;transition:background .2s,opacity .2s}
.press:first-child{background:#ffd95a;color:#111214}
.press:hover{background:rgb(255 255 255/.22)}
.press:first-child:hover{background:#ffe588}
.press:focus-visible,.press.chosen{box-shadow:0 0 0 2px #111214,0 0 0 4px #ffd95a}
.line{position:relative}
input{display:block;width:100%;padding:${em(7)} ${em(36)} ${em(7)} ${em(12)};border-radius:${em(10)};background:rgb(255 255 255/.08);box-shadow:inset 0 0 0 1px rgb(255 255 255/.13);outline:none;caret-color:#ffd95a;cursor:text}
input::placeholder{color:rgb(255 255 255/.52)}
input:focus{box-shadow:inset 0 0 0 1.5px #ffd95a}
.go{position:absolute;right:${em(4)};top:50%;width:${em(27)};height:${em(27)};margin-top:${em(-13.5)};display:grid;place-items:center;border-radius:${em(8)};cursor:pointer}
.go svg{width:${em(16)};height:${em(16)};transform:rotate(90deg)}
.go .rim{display:none}
.go .ink{fill:rgb(255 255 255/.5)}
.go:hover,.go:focus-visible{background:rgb(255 255 255/.12)}
input:not(:placeholder-shown)+.go .ink{fill:#ffd95a}
button{outline:none}
.done::before{animation:turn 2.4s linear infinite}
.done .press,.done .line{opacity:.42;cursor:default}
.done .press.chosen{opacity:1}
.done :disabled{cursor:default}
@keyframes turn{to{--turn:360deg}}
@keyframes rise{from{opacity:0;transform:translateY(8px) scale(.98)}}
@media(prefers-reduced-motion:reduce){*,::before,::after{animation-duration:.01s!important;animation-iteration-count:1!important;transition:none!important}}
`;

const WORDS = {
  placeholder: 'Tell your agent…',
  open: 'Talk to your agent',
  fold: 'Fold the chat away',
  send: 'Send',
  // In a word, and in the sentence that the introduction shows.
  state: {
    listening: ['Listening', 'Your agent is listening'],
    waiting: ['Waiting for you', 'Your agent waits while you write'],
    working: ['Working', 'Your agent reads this before its next step'],
    away: ['Away', 'Your agent reads this when it comes back'],
  },
  sent: 'Sent',
  read: 'Read',
  card: {title: 'From your agent', close: 'Close', send: 'Send', open: 'Your agent', sent: 'Waiting for your agent', read: 'Working'},
};

function attachGuide({css, chatCss, cardCss, shape, words, limit, binding, pause}, createCursor) {
  // Always `document`, never a copy: a pop-up keeps its window while another document moves in.
  if (window.top !== window || document.contentType !== 'text/html') return;
  globalThis.pwGuide?.({gone: true});
  const tell = message => globalThis[binding](JSON.stringify(message));

  const make = (name, attributes = {}, ...children) => {
    const node = /^(svg|path)$/.test(name) ? document.createElementNS('http://www.w3.org/2000/svg', name)
      : document.createElement(name);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    node.append(...children);
    return node;
  };
  const icon = (width, height, ...lines) => make('svg', {viewBox: `0 0 ${width} ${height}`, 'aria-hidden': 'true'},
    ...lines.map(d => make('path', {d})));
  const host = make('x-pw-guide');
  host.style.cssText = 'all:initial!important;position:fixed!important;inset:0!important;display:block!important;'
    + 'pointer-events:none!important;z-index:2147483647!important;contain:strict!important';
  const root = host.attachShadow({mode: 'closed'});
  const flare = make('div', {class: 'flare'});
  const frame = make('iframe', {class: 'corner', title: words.open});
  const beside = make('iframe', {class: 'beside', title: words.card.title});
  const count = make('b');
  const button = make('button', {class: 'button', type: 'button', 'aria-label': words.open}, createCursor(document, shape), count);
  const all = make('div', {class: 'working'}, make('div', {class: 'light'}), flare, beside, frame, button);
  root.append(all);

  // This part moves into the frame, and moves again when a page throws the frame out.
  const talk = make('ol', {class: 'talk', role: 'log', 'aria-live': 'polite'});
  const past = make('div', {class: 'past'}, talk);
  const field = make('textarea', {rows: 1, maxlength: limit, dir: 'auto', placeholder: words.placeholder,
    'aria-label': words.open, autocomplete: 'off'});
  const send = make('button', {class: 'send', type: 'button', 'aria-label': words.send}, createCursor(document, shape));
  const fold = make('button', {class: 'fold', type: 'button', 'aria-label': words.fold, title: words.fold}, icon(16, 16, 'M3 5.5 8 10.5 13 5.5'));
  const short = make('span', {class: 'short'});
  const long = make('span', {class: 'long'});
  const state = make('div', {class: 'state'}, make('i'), short, long, fold);
  const card = make('div', {class: 'card'}, state, make('div', {class: 'line'}, field, send));
  const chat = make('div', {class: 'chat working'}, past, card);
  const is = (name, on) => { for (const node of [all, chat]) node.classList.toggle(name, on); };

  let act = '';           // what the agent does right now: 'mouse', 'keys', 'script' or nothing
  let keys = null;        // the keys it is about to press, if known. All others are the person's
  let left = 0;           // how many of them come later. The agent says it before each key
  let writing = false;    // the person has started a message
  let last = -Infinity;   // when they last did something in the chat
  let mine = false;       // their place is in the chat, also when the agent or a new page has the focus
  let before = null;      // what had the focus in the page before they came here
  let hushed = false;     // the page has not been told that the focus went into the chat
  let opened = false;     // this press of the mouse has opened the chat
  let pressing = false;   // the mouse went down on the chat, and has not come up there yet
  let told = false;       // the agent's process has said whether the person was writing on the last page
  const early = [];       // the keys until then
  const born = performance.now();
  let ready = null;       // the document that has started up
  let intro = false;
  let over = false;
  let heard = performance.now();
  let patience = 250;     // how long a page that threw the chat out is left alone
  let shone = -Infinity;

  const isOpen = () => all.classList.contains('open');
  const isNew = () => all.classList.contains('intro');
  const inside = () => document.activeElement === host;
  const inFrame = () => /^(I?FRAME|OBJECT|EMBED)$/.test(document.activeElement?.nodeName);
  const since = moment => performance.now() - moment;
  const report = active => {
    if (active) last = performance.now();
    writing = active || writing && isOpen() && !!field.value;
    tell({type: 'draft', text: field.value, open: isOpen(), focused: mine, active: !!active});
  };
  const fit = () => {
    field.style.height = '36px';
    field.style.height = Math.min(field.scrollHeight || 36, 132) + 'px';
    is('full', !!field.value.trim());
  };
  // The frame is as tall as what is in it, so the rest of the page can be clicked.
  const size = () => {
    frame.style.height = talk.offsetHeight + 28 + (card.offsetHeight ? card.offsetHeight + 40 : 74) + 'px';
  };
  // The agent's keys go to whatever has the focus, so that stays where it is until the agent is done.
  const held = () => act === 'keys' || act === 'script';
  const enter = () => {
    mine = true;
    if (held()) return;
    if (!inside()) before = document.activeElement;
    field.focus({preventScroll: true});
  };
  const leave = () => {
    if (!inside()) return;
    field.blur();
    offer?.input?.blur();
    window.focus();
    if (before?.isConnected) before.focus?.({preventScroll: true});
  };
  const melt = name => {
    is(name, false);
    is('melts', true);
    setTimeout(() => is('melts', false), 260);
  };
  const show = () => { is('melts', false); is('intro', false); is('open', true); fit(); enter(); report(true); };
  const hide = () => {
    mine = false;
    leave();
    if (isOpen()) { melt('open'); setTalk(asked ? [asked] : []); }  // a question stays until it is answered
    report();
  };
  let asked = null;       // the question that waits for an answer
  let askedAt = 0;
  const submit = () => {
    const message = field.value.trim();
    if (!message) return;
    field.value = '';
    fit();
    last = performance.now();
    past.scrollTop = 0;
    tell({type: 'send', text: message});
    enter();
    report();
  };

  // What happens in the frame. The page hears nothing of it.
  const handle = {
    pointerdown: () => {
      if (!inside()) before = document.activeElement;
      mine = true;
      opened = !isOpen();  // they pressed the introduction, or something the agent said
      if (opened && !event.target.closest('.choice')) show();
    },
    // A button leaves the focus where it is, and the agent's keys need it for a moment.
    mousedown: event => { if (opened || held() || event.target.closest('button')) event.preventDefault(); },
    click: event => {
      const pressed = event.target.closest('button');
      if (pressed?.classList.contains('choice')) {
        // A button that comes up right under a press was not meant.
        if (!act && asked && pressed.dataset.question === asked.id && since(askedAt) > 700)
          tell({type: 'send', question: asked.id, choice: Number(pressed.dataset.index)});
        return;
      }
      if (pressed === fold) hide();
      else if (pressed === send) submit();
    },
    input: () => { fit(); report(true); },
    keydown: event => {
      if (held()) return pressed(event) ? event.preventDefault() : type(event);
      if (event.isComposing) return;
      if (event.key === 'Tab') setTimeout(() => { mine = inside(); });
      else if (event.key === 'Escape') hide();
      else if (event.target === field) {
        if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit(); }
      } else if (event.key.length === 1 && !event.metaKey && !event.ctrlKey && !event.target.closest('button')) field.focus();
    },
    focus: () => { mine = true; if (isNew()) show(); else if (!over) report(); },
    blur: () => {
      if (!act) setTimeout(() => { if (inFrame()) mine = false; });  // they clicked into another one
      if (!over) report();
    },
  };
  const onChat = event => { if (event.isTrusted) handle[event.type](event); };

  // Is this the agent's next key? If both press the same one at that moment, it does not matter
  // who gets which: the agent's own comes right after, and then goes where theirs was meant to go.
  const pressed = ({key = '', code = ''}) => {
    if (act !== 'keys' || !keys) return act === 'keys';
    const found = keys.length > left && (keys[0] === key || keys[0] === code);
    if (found) keys.shift();
    return found;
  };
  // Does with a key what the field would have done with it.
  const type = event => {
    const {key} = event;
    if (held()) event.preventDefault();  // the page has the focus, and this is not for the page
    if (event.metaKey || event.ctrlKey || key.length > 1 && !/^(Enter|Backspace|Escape)$/.test(key)) return;
    event.preventDefault();
    if (key === 'Escape') return hide();
    if (key === 'Enter' && !event.shiftKey) return submit();
    const {value, selectionStart: from, selectionEnd: to} = field;
    const back = key === 'Backspace' && from === to ? [...value.slice(0, from)].at(-1)?.length || 0 : 0;
    field.setRangeText(key === 'Backspace' ? '' : key === 'Enter' ? '\n' : key, from - back, to, 'end');
    handle.input();
  };
  // The agent clicked somewhere, or a new page came, and the person just writes on. Then the key
  // is for the chat, not for the page. The chat itself takes a moment to appear on a new page.
  const writeOn = event => {
    if (pressed(event)) return;
    const {key = '', metaKey, ctrlKey} = event;
    const writes = key.length === 1 ? key === 'v' || !metaKey && !ctrlKey
      : /^(Enter|Backspace|Delete|Escape|Arrow\w+|Dead|Process)$/.test(key);
    if (!writes || told && !(mine && isOpen() && since(last) < 120000)) return;
    if (!host.isConnected && (ready === document || since(born) > (told ? 10000 : 1000))) return;
    event.stopImmediatePropagation();
    if (!told) {
      event.preventDefault();
      early.push(event);
      return;
    }
    if (host.isConnected) enter();
    type(event);
  };
  // This code is there before the page's own. What has to do with the chat ends here, so the
  // page's shortcuts and focus traps do not react, and an open menu stays open.
  const onEvent = event => {
    const {target, type: name} = event;
    if (target === host) {
      event.stopImmediatePropagation();
      if (!event.isTrusted) return;
      if (name === 'mousedown') {
        event.preventDefault();
        pressing = event.button === 0;
      // The agent shares the mouse. If it presses in the middle of theirs, there is never a click.
      } else if (name === 'click' || name === 'mouseup' && pressing) {
        pressing = false;
        show();
      }
    } else if (target === window && (name === 'blur' ? inside() : name === 'focus' && hushed)) {
      event.stopImmediatePropagation();
      hushed = name === 'blur';
    } else if (event.isTrusted && name === 'keydown') {
      writeOn(event);
    } else if (event.isTrusted && name === 'pointerdown' && !act) {
      mine = false;
    }
  };
  const EVENTS = ('keydown keypress keyup focus blur focusin focusout pointerdown pointerup mousedown mouseup '
    + 'click dblclick auxclick contextmenu').split(' ');
  const PASSIVE = ['wheel', 'touchstart', 'touchmove', 'touchend'];

  const lines = new Map();
  function setTalk(wanted) {
    asked = wanted.find(line => line.choices) || null;
    for (const [id, node] of lines) {
      if (id !== asked?.id) node.querySelectorAll('.choice').forEach(button => button.remove());
      if (wanted.some(line => line.id === id)) continue;
      lines.delete(id);
      node.classList.add('leaves');
      setTimeout(() => node.remove(), 260);
    }
    let next = null;  // from the last to the first: older lines can come later, when the chat opens
    for (const {id, from, text, read, choices} of [...wanted].reverse()) {
      let node = lines.get(id);
      if (!node) {
        node = make('li', {class: from, dir: 'auto'}, make('span', {}, text));
        if (choices) askedAt = performance.now();
        choices?.forEach((label, index) => node.append(make('button', {
          class: 'choice', type: 'button', 'data-question': id, 'data-index': index, dir: 'auto',
        }, label)));
        // One tick: sent. Two: your agent has read it.
        if (from === 'person') node.append(make('i', {class: 'tick', role: 'img'}, icon(17, 11, 'M1 5.9 4.3 9.2 11 1.6', 'M8.2 8.2 9.2 9.2 16 1.6')));
        lines.set(id, node);
        talk.insertBefore(node, next);
      }
      next = node;
      if (from !== 'person') continue;
      node.classList.toggle('read', !!read);
      for (const name of ['aria-label', 'title']) node.lastChild.setAttribute(name, read ? words.read : words.sent);
    }
    is('speaks', lines.size > 0);
  }

  // Is this what the person sees, and has it been there for a moment? A website could move it under
  // their mouse or make it invisible, right before they press something else.
  const stands = (part, seen) => {
    const {x, y, width} = part.getBoundingClientRect();
    const same = seen && Math.abs(seen.x - x) + Math.abs(seen.y - y) + Math.abs(seen.width - width) < 4;
    const shown = [host, document.documentElement].every(node => {
      const {opacity, visibility, filter} = getComputedStyle(node);
      return opacity === '1' && visibility === 'visible' && filter === 'none';
    });
    return same && shown ? seen : {x, y, width, at: performance.now()};
  };

  // -- the card with the agent's own buttons ------------------------------
  let offer = null;       // {id, at, element, node, who, input, born, seen, lostAt}
  const AROUND = 14;      // the light around the card has this much room in its frame
  let wantedCard = null;  // one that waits for its place: the agent's command shows it to us in the page
  const tellCard = (id, state) => tell({type: 'card', id, state});
  const fillCard = (inner, node) => {
    inner.adoptedStyleSheets = sheet(beside.contentWindow, cardCss);
    inner.body.replaceChildren(node);
  };
  const closeCard = () => {
    offer = null;
    beside.classList.remove('on');
    beside.contentDocument?.body.replaceChildren();
  };
  const press = (event, answer) => {
    if (!event.isTrusted || act || !offer || offer.node.classList.contains('done')) return;
    if (since(offer.born) < 700 || since(offer.seen.at) < 300 || stands(beside, offer.seen) !== offer.seen) return;
    tell({type: 'press', id: offer.id, input: offer.input?.value.trim() || '', ...answer});
    return true;
  };
  // The size of the text that people read there: the one with the most letters. A title is not it.
  const textSize = element => {
    const sizes = new Map();
    for (const node of [element, ...element.querySelectorAll('*')].slice(0, 400)) {
      const letters = [...node.childNodes].reduce((sum, child) => sum + (child.nodeType === 3 ? child.data.trim().length : 0), 0)
        || (/^(INPUT|TEXTAREA)$/.test(node.nodeName) ? node.value.length : 0);
      if (!letters) continue;
      const size = parseFloat(getComputedStyle(node).fontSize);
      sizes.set(size, (sizes.get(size) || 0) + letters);
    }
    const [most] = [...sizes].sort((a, b) => b[1] - a[1])[0] || [parseFloat(getComputedStyle(element).fontSize)];
    return Math.min(16, Math.max(13, most || 14));
  };
  const placesOf = at => { try { return at ? document.querySelectorAll(at) : []; } catch { return []; } };
  function drawCard({id, at, parts}, element) {
    const inner = beside.contentDocument;
    if (!inner) return tellCard(id, 'locked');
    if (document.querySelector(':modal')) return tellCard(id, 'dialog');  // nothing outside it can be pressed
    const close = make('button', {class: 'close', type: 'button', 'aria-label': words.card.close, title: words.card.close}, icon(14, 14, 'M2.5 2.5 11.5 11.5', 'M11.5 2.5 2.5 11.5'));
    const who = make('span', {}, words.card.open);
    const node = make('div', {class: 'card', role: 'group', 'aria-label': words.card.title, dir: 'auto'}, make('div', {class: 'who'}, createCursor(document, shape), who, close));
    close.addEventListener('click', event => press(event, {closed: true}));
    for (const text of parts.texts) node.append(make('p', {}, text));
    if (parts.buttons.length) node.append(make('div', {class: 'buttons'}, ...parts.buttons.map((label, index) => {
      const one = make('button', {class: 'press', type: 'button'}, label);
      one.addEventListener('click', event => { if (press(event, {button: index})) one.classList.add('chosen'); });
      return one;
    })));
    let input = null;
    if (parts.input) {
      input = make('input', {type: 'text', maxlength: limit, placeholder: parts.input, 'aria-label': parts.input, autocomplete: 'off', dir: 'auto'});
      input.addEventListener('input', event => { if (event.isTrusted) tell({type: 'typing'}); });
      const go = make('button', {class: 'go', type: 'button', 'aria-label': words.card.send, title: words.card.send}, createCursor(document, shape));
      const write = event => { if (input.value.trim()) press(event, {}); };
      input.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.isComposing) write(event); });
      go.addEventListener('click', write);
      node.append(make('div', {class: 'line'}, input, go));
    }
    fillCard(inner, node);
    const size = textSize(element);
    node.style.fontSize = size + 'px';
    beside.style.width = Math.round(size * 292 / 14) + 2 * AROUND + 'px';
    offer = {id, at, element, node, who, input, born: performance.now(), seen: null, lostAt: 0};
    placeCard();
    tellCard(id, 'shown');
  }
  const stateOfCard = state => {
    offer.who.textContent = words.card[state];
    offer.node.classList.toggle('done', state !== 'open');
    for (const node of offer.node.querySelectorAll('.press,.go,input')) node.disabled = state !== 'open';
  };
  // Beside its place if there is room, otherwise below or above it.
  function placeCard() {
    if (!offer) return;
    if (!offer.element.isConnected) {
      const found = placesOf(offer.at);  // the page has drawn it again
      if (found.length === 1) offer.element = found[0];
    }
    if (!offer.element.isConnected) {
      offer.lostAt ||= performance.now();
      if (since(offer.lostAt) > 1500) { tellCard(offer.id, 'gone'); closeCard(); }
      return;
    }
    offer.lostAt = 0;
    const {left, right, top, bottom, width, height} = offer.element.getBoundingClientRect();
    const [wide, high] = [beside.offsetWidth, offer.node.offsetHeight + 2 * AROUND];
    const [across, down] = [document.documentElement.clientWidth || innerWidth, innerHeight];
    const inSight = width && height && right > 0 && bottom > 0 && left < across && top < down
      && getComputedStyle(offer.element).visibility === 'visible';
    let [x, y] = [left - wide + AROUND / 2, top - AROUND];
    if (x < 0) x = right + wide <= across ? right - AROUND / 2 : Math.min(Math.max(0, left - AROUND), across - wide);
    if (x + AROUND < right && x + wide - AROUND > left) y = bottom + high <= down ? bottom : top - high >= 0 ? top - high : down - high;
    Object.assign(beside.style, {height: high + 'px', left: Math.max(0, x) + 'px', top: Math.max(0, Math.min(y, down - high)) + 'px'});
    beside.classList.toggle('on', !!inSight);
    offer.seen = stands(beside, inSight ? offer.seen : null);
  }
  function setCard(wanted) {
    if (wantedCard) window.removeEventListener(wantedCard.event, foundPlace, true);
    wantedCard = null;
    if (!wanted) return closeCard();
    if (offer?.id === wanted.id) return stateOfCard(wanted.state);
    if (wanted.event) {
      wantedCard = wanted;
      window.addEventListener(wanted.event, foundPlace, true);
    } else if (offer) {
      drawCard({...wanted, at: offer.at}, offer.element);
    } else {
      tellCard(wanted.id, 'gone');
    }
  }
  function foundPlace(event) {
    event.stopImmediatePropagation();
    if (!host.isConnected) return;  // not on the page yet: the command asks again
    const wanted = wantedCard;
    window.removeEventListener(wanted.event, foundPlace, true);
    wantedCard = null;
    event.preventDefault();
    drawCard(wanted, event.composedPath()[0]);
  }

  // The agent's process says something every minute. If it is gone, so is the light.
  const alone = () => performance.now() - heard > 150000;
  const sheet = (view, text) => {  // a style sheet belongs to one document
    const made = new view.CSSStyleSheet();
    made.replaceSync(text);
    return [made];
  };
  const place = () => {
    if (over || alone() || ready !== document || !document.documentElement || document.contentType !== 'text/html') return;
    if (host.isConnected && host.ownerDocument === document) return;
    document.documentElement.append(host);
    root.adoptedStyleSheets = sheet(window, css);
    for (const node of [document, document.documentElement]) changes.observe(node, {childList: true});
    // A page that is locked into a sandbox keeps us out of the frame as well. Then there is only the light.
    const inner = frame.contentDocument;
    is('mute', !inner);
    if (!inner) return;
    const view = frame.contentWindow;
    inner.adoptedStyleSheets = sheet(view, chatCss);
    inner.body.append(chat);
    for (const type of Object.keys(handle)) view.addEventListener(type, onChat, true);
    const sizes = new view.ResizeObserver(size);
    for (const node of [talk, card]) sizes.observe(node);
    fit();
    if (offer) fillCard(beside.contentDocument, offer.node);
    // The page of the setup points at the box, so there it stays open until they use it.
    const setup = document.querySelector('meta[name="browser-sense"][content="setup"]');
    if (!intro && !setup || isOpen()) return;
    is('intro', true);
    if (setup) return;
    setTimeout(function finish() {
      // The chat gets smaller, and what is in it moves. Not while they are about to press an answer.
      if (host.isConnected && isNew() && asked) return setTimeout(finish, 1000);
      if (isNew()) melt('intro');
      if (host.isConnected) tell({type: 'introduced'});
      intro = false;
    }, 6000);
  };
  // When the agent points at something under the chat, the chat opens at that point and nowhere
  // else. A press of the person's must never fall through it onto the page.
  const letThrough = point => {
    const covered = point && [frame, button, beside].some(part => {
      if (part === beside && !offer) return false;
      const {left, right, top, bottom} = part.getBoundingClientRect();
      return point.x >= left - 1 && point.x <= right + 1 && point.y >= top - 1 && point.y <= bottom + 1;
    });
    all.style.clipPath = covered ? `path(evenodd, "M0 0H99999V99999H0ZM${point.x - 3} ${point.y - 3}h6v6h-6Z")` : '';
  };
  const shine = () => {
    if (since(shone) < 1150) return;
    shone = performance.now();
    flare.classList.remove('on');
    void flare.offsetWidth;
    flare.classList.add('on');
  };
  const apply = message => {
    if (over) return;
    heard = performance.now();
    if (message.act && !message.must && writing && since(last) < pause) return 'writing';
    if (message.gone) {
      over = true;
      changes.disconnect();
      host.remove();
      for (const type of [...EVENTS, ...PASSIVE]) window.removeEventListener(type, onEvent, true);
      clearInterval(cardTimer);
      return;
    }
    if (message.mode) {
      for (const mode of Object.keys(words.state)) is(mode, mode === message.mode);
      [short.textContent, long.textContent] = words.state[message.mode];
      state.title = long.textContent;
    }
    if (message.talk) setTalk(message.talk);
    if ('card' in message) setCard(message.card);
    if ('unseen' in message) count.textContent = message.unseen || '';
    if ('hidden' in message) host.style.setProperty('opacity', message.hidden ? '0' : '1', 'important');
    if (message.intro) intro = true;
    if (message.draft) {
      field.value = message.draft.text;
      fit();
      if (message.draft.open) is('open', true);
      mine = message.draft.open && message.draft.focused;
      last = performance.now() - message.draft.idle;
    }
    if ('draft' in message) {
      told = true;
      if (mine) early.forEach(type);
    }
    place();
    if ('act' in message) {
      act = message.act;
      keys = message.keys || null;
      left = 0;
      letThrough(act === 'mouse' && message.at);
      if (act) { shine(); leave(); }
      // Keys in a frame of the page do not pass by here, so the person gets the focus back at once.
      else if (mine && isOpen() && inFrame()) enter();
    }
    if ('left' in message) left = message.left;
  };
  globalThis.pwGuide = apply;

  // Wait until the page has started up: some frameworks give up when they meet an unknown element earlier.
  const start = () => {
    const now = document;
    setTimeout(() => { if (now === document && ready !== now) { ready = now; apply({}); } }, 250);
  };
  const startLater = () => {
    const now = document;
    setTimeout(() => { if (now === document) start(); }, 2500);
  };
  // A page that comes back from the browser's memory is a page the agent has to be told about again.
  const comeBack = event => { if (event.persisted && !over) tell({type: 'ready'}); };
  // Adding a listener twice does nothing. A page that calls document.open() removes them all.
  const listen = () => {
    for (const type of EVENTS) window.addEventListener(type, onEvent, true);
    for (const type of PASSIVE) window.addEventListener(type, onEvent, {capture: true, passive: true});
    window.addEventListener('load', start);
    window.addEventListener('DOMContentLoaded', startLater);
    window.addEventListener('pageshow', comeBack);
    changes.observe(document, {childList: true});
    if (document.readyState === 'complete') start();
  };
  const changes = new MutationObserver(() => {
    if (over) return;
    listen();
    if (ready !== document || host.isConnected) return;
    setTimeout(place, patience);
    patience = Math.min(patience * 2, 60000);
  });
  listen();
  setInterval(() => { if (alone()) host.remove(); }, 60000);
  const cardTimer = setInterval(placeCard, 100);
  for (const type of ['scroll', 'resize']) window.addEventListener(type, () => { if (offer) requestAnimationFrame(placeCard); }, {capture: true, passive: true});
  tell({type: 'ready'});
}

const guideSource = options => `(${attachGuide})(${JSON.stringify({css: CSS, chatCss: CHAT_CSS, cardCss: CARD_CSS, shape, words: WORDS, ...options})}, ${createCursor})`;

module.exports = {CSS, CHAT_CSS, CARD_CSS, WORDS, attachGuide, guideSource};
