"""`pw listen`: page-change listeners that deliver one JSON batch per `next`.

The observer and its queue live inside the page (`window.__pwListen`), so the
adapter itself stays stateless between commands. `next` waits in short rounds
and releases the session lock between them, so other `pw` commands for the same
session keep working while an agent waits in the background.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, ContextManager

import pw_system as system
from pw_notes import LOOK_SECONDS, Mail

KINDS = ("added", "removed", "text", "attr")
DEFAULT_ON = "added,text"
DEFAULT_NAME = "default"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
REF_RE = re.compile(r"^(?:f\d+)?e\d+$")
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,63}$")
NEW_AT = ("end", "start")
# Commands whose page effects should not wake the agent that issued them.
INTERACTION_COMMANDS = frozenset(
    "open goto type click dblclick fill drag drop hover select upload check uncheck "
    "press keydown keyup mousemove mousedown mouseup mousewheel reload go-back go-forward "
    "replace".split()
)
# These act on the page without any input event the page could notice.
SILENT_COMMANDS = frozenset(("dialog-accept", "dialog-dismiss"))
SELF_GRACE_MS = 1500
ACTION_WINDOWS = 20
ROUND_SECONDS = 2.0
ROUND_GAP_SECONDS = 0.2
POLL_MS = 150
DEBOUNCE_CAP_MS = 5000
TARGET_GRACE_MS = 10_000
RUN_CODE_ATTEMPTS = 3
CALL_TIMEOUT_SECONDS = 45.0  # Upper bound for one upstream call (a round is ~2s plus debounce).
RETRY_SECONDS = 1.0
MAX_QUEUE = 200
MAX_ITEMS = 50
MAX_TEXT = 300
MAX_PAGE = 200_000  # With --reload: how much of the text is compared.
HELD_UP_SECONDS = 10.0
QUIET_MS = 1000
MAX_KEYS = 5000  # Item ids a --key listener remembers; the oldest are forgotten first.
EXIT_EVENT = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_LOST = 3
EXIT_TIMEOUT = 124  # Same as coreutils `timeout`.
ITEM_FIELDS = ("seq", "kind", "key", "text", "tag", "role", "label", "attr", "before", "after")
LOST_HINTS = {
    "page_changed": "The page reloaded, navigated away or its tab closed. Run `pw listen start` again.",
    "target_removed": "The watched element left the page and no unique replacement matched its selector. "
                      "Take a snapshot and run `pw listen start` on the new element.",
    "stopped": "The listener was stopped.",
    "closed": "The browser was closed.",
}


class ListenError(RuntimeError):
    pass


@dataclass
class Bridge:
    """What `pw listen` needs from the adapter, injected to avoid an import cycle."""

    session: str
    root: Path
    lock: Callable[[], ContextManager[None]]
    run_code: Callable[[str], object]
    is_open: Callable[[], bool]
    redact: Callable[[str], str]
    mail: Mail


# --------------------------------------------------------------------------
# Arguments


def _duration(value: str, *, allow_zero: bool = False) -> float:
    raw = value.strip().lower()
    units = (("ms", 0.001), ("s", 1.0), ("m", 60.0), ("h", 3600.0))
    multiplier = 1.0
    for suffix, factor in units:
        if raw.endswith(suffix):
            raw, multiplier = raw[: -len(suffix)], factor
            break
    try:
        seconds = float(raw) * multiplier
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid duration: {value}") from exc
    if not math.isfinite(seconds) or seconds < 0 or (seconds == 0 and not allow_zero):
        raise argparse.ArgumentTypeError(f"invalid duration: {value}")
    return seconds


MAX_DEBOUNCE_SECONDS = 30.0
MIN_RELOAD_SECONDS = 60.0


def _min_reload_seconds() -> float:
    raw = os.environ.get("PW_LISTEN_MIN_RELOAD_SECONDS")
    if not raw:
        return MIN_RELOAD_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return MIN_RELOAD_SECONDS
    return value if math.isfinite(value) and value > 0 else MIN_RELOAD_SECONDS


def _debounce(value: str) -> float:
    seconds = _duration(value, allow_zero=True)
    if seconds > MAX_DEBOUNCE_SECONDS:
        raise argparse.ArgumentTypeError(
            f"debounce {value!r} ({seconds:g}s) exceeds the {MAX_DEBOUNCE_SECONDS:g}s limit; "
            "plain numbers mean seconds (use e.g. 500ms for milliseconds)"
        )
    return seconds


def timeout(value: str) -> float | None:
    if value.strip().lower() in {"none", "never"}:
        return None
    seconds = _duration(value, allow_zero=True)
    return None if seconds == 0 else seconds


def _name(value: str) -> str:
    if not NAME_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "listener names use 1-40 letters, digits, '.', '_' or '-'"
        )
    return value


def _kinds(value: str) -> list[str]:
    parts = [part.strip().lower() for part in value.split(",") if part.strip()]
    if parts == ["any"]:
        return list(KINDS)
    unknown = [part for part in parts if part not in KINDS]
    if not parts or unknown:
        raise argparse.ArgumentTypeError(
            f"--on takes a comma list of {', '.join(KINDS)} or 'any'"
        )
    return [kind for kind in KINDS if kind in parts]


def _attribute(value: str) -> str:
    if not KEY_RE.fullmatch(value):
        raise argparse.ArgumentTypeError("--key takes an attribute name, such as data-id")
    return value


def _csv(value: str) -> list[str]:
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if not parts:
        raise argparse.ArgumentTypeError("expected a comma-separated list")
    return parts


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="pw listen",
        description="Listen for page changes and receive them as JSON, one batch per `next`.",
    )
    actions = root.add_subparsers(dest="action", required=True, metavar="start|next|list|stop")

    start = actions.add_parser("start", help="attach a listener to an element or the page")
    start.add_argument("target", nargs="?",
                       help="CSS selector (re-attaches if the element is replaced) or snapshot ref; "
                            "omit for the whole page")
    start.add_argument("--name", type=_name, default=DEFAULT_NAME, help="listener name (default: default)")
    start.add_argument("--on", type=_kinds, default=_kinds(DEFAULT_ON), metavar="KINDS",
                       help="added,removed,text,attr or any (default: added,text)")
    start.add_argument("--match", help="keep only changes whose text contains this (or /regex/flags)")
    start.add_argument("--stays", type=_duration, metavar="TIME",
                       help="with --match: wake only after the text stays matching for this long "
                            "without a break; a change that stops matching starts the count again")
    start.add_argument("--reload", type=_duration, metavar="TIME",
                       help="reload the page on this interval and wake when the target text changes "
                            "(min 1m; cannot be combined with --stays, --key or --on)")
    start.add_argument("--attributes", type=_csv, metavar="NAMES",
                       help="with --on attr: only these attribute names")
    start.add_argument("--debounce", type=_debounce, default=0.5, metavar="TIME",
                       help="wait until changes are quiet this long, then deliver them together; "
                            "plain numbers mean seconds, max 30s (default: 500ms)")
    start.add_argument("--key", type=_attribute, metavar="ATTR",
                       help="for lists that re-render (chats, feeds): identify items by this attribute, "
                            "e.g. data-id, and report each item once; rows the page adds back and "
                            "additions without the attribute are ignored")
    start.add_argument("--new-at", choices=NEW_AT, dest="new_at",
                       help="with --key: new items appear at this end of the list; unseen items that "
                            "appear elsewhere (older history loaded by scrolling) are not reported")

    wait = actions.add_parser("next", help="wait for the next batch of changes")
    wait.add_argument("name", nargs="?", type=_name, help="listener name; omit for any listener")
    wait.add_argument("--timeout", type=timeout, default=600.0, metavar="TIME",
                      help="give up after this long, exit 124 (default: 10m; 0 waits forever)")
    wait.add_argument("--include-self", action="store_true",
                      help="also deliver changes caused by this session's own pw actions")

    actions.add_parser("list", help="show listeners and their pending changes")

    stop = actions.add_parser("stop", help="remove listeners")
    stop.add_argument("name", nargs="?", type=_name)
    stop.add_argument("--all", action="store_true")
    return root


# --------------------------------------------------------------------------
# Local state: listener registry and this session's recent action windows


def _state_dir(root: Path) -> Path:
    path = root / "listen"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _registry_path(root: Path, session: str) -> Path:
    return _state_dir(root) / f"{session}.json"


def load_registry(root: Path, session: str) -> dict[str, dict]:
    path = _registry_path(root, session)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    listeners = payload.get("listeners") if isinstance(payload, dict) else None
    if not isinstance(listeners, dict):
        return {}
    return {name: entry for name, entry in listeners.items() if isinstance(entry, dict)}


def save_registry(root: Path, session: str, listeners: dict[str, dict]) -> None:
    path = _registry_path(root, session)
    if not listeners:
        path.unlink(missing_ok=True)
        return
    system.write_private(path, json.dumps({"version": 1, "listeners": listeners}))


def _actions_path(root: Path, session: str) -> Path:
    return _state_dir(root) / f"{session}.actions.json"


def record_action(root: Path, session: str, started: float, ended: float, silent: bool = False) -> None:
    """Remember when this session acted, so `next` can skip the echo of its own actions."""
    if not any(entry.get("state") == "active" for entry in load_registry(root, session).values()):
        return
    path = _actions_path(root, session)
    windows = load_actions(root, session)
    windows.append([int(started * 1000), int(ended * 1000), *([1] if silent else [])])
    system.write_private(path, json.dumps(windows[-ACTION_WINDOWS:]))


def load_actions(root: Path, session: str) -> list[list[int]]:
    try:
        payload = json.loads(_actions_path(root, session).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(payload, list):
        return []
    return [
        [int(value) for value in item]
        for item in payload
        if isinstance(item, list) and len(item) in (2, 3) and all(isinstance(v, (int, float)) for v in item)
    ]


def windows_on_page(windows: list[list[int]], hands: object) -> list[list[int]]:
    """Keep the actions that touched this page, from the moment they touched it.

    `hands` holds the times of input events the page saw. Without it, an action in
    another tab, or the second a command needs to start, would hide real changes.
    """
    if not isinstance(hands, list):
        return windows
    touched = []
    for window in windows:
        start, end = window[0], window[1]
        inside = [at for at in hands if start - 50 <= at <= end + 50]
        if len(window) > 2:
            touched.append([start, end])
        elif inside:
            touched.append([int(min(inside)), end])
    return touched


def is_self(at_ms: float, windows: list[list[int]], grace_ms: int = SELF_GRACE_MS) -> bool:
    return any(window[0] - 50 <= at_ms <= window[1] + grace_ms for window in windows)


# --------------------------------------------------------------------------
# In-page code. INSTALL runs inside the page; the *_code() helpers return
# `pw run-code` functions that run in the Playwright process.

INSTALL_JS = r"""
([root, cfg]) => {
  try {
    const state = window.__pwListen || (window.__pwListen = { version: 1, listeners: {} });
    const previous = state.listeners[cfg.name];
    if (previous) {
      try { if (typeof previous.dispose === 'function') previous.dispose(); else previous.observer.disconnect(); }
      catch (_) {}
    }
    const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'LINK', 'META']);
    const norm = value => String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
    const words = value => new Set((norm(value).toLowerCase().match(/[\p{L}\p{N}]+/gu) || []).slice(0, 40));
    if (!state.hands) {
      // When this page was touched, and the last things typed into it. Both stay in the page.
      state.hands = [];
      state.said = [];
      state.touched = new Set();  // fields that somebody changed by hand, for --reload
      state.typedAt = 0;
      const note = event => {
        const at = Date.now();
        if (at - (state.hands[state.hands.length - 1] || 0) > 20) state.hands.push(at);
        if (state.hands.length > 500) state.hands.shift();
        if (event.type !== 'input') return;
        const field = event.composedPath ? event.composedPath()[0] : event.target;
        if (field && event.isTrusted) { state.touched.add(field); state.typedAt = at; }
        if (!field || ['password', 'file', 'checkbox', 'radio'].includes(field.type)) return;
        const text = typeof field.value === 'string' ? field.value : field.isContentEditable ? field.innerText : '';
        const typed = words(text);
        if (!typed.size) return;
        // Letter by letter, but one text. A long one takes seconds, and others write meanwhile.
        const last = state.said[state.said.length - 1];
        if (last && !last.sentAt && last.field === field && text.startsWith(last.text)) Object.assign(last, { text, words: typed });
        else state.said.push({ at, field, text, words: typed, sentAt: 0 });
        if (state.said.length > 50) state.said.shift();
      };
      for (const type of ['pointerdown', 'pointerup', 'mousemove', 'mousedown', 'click', 'keydown', 'keyup', 'input',
        'change', 'wheel', 'drop', 'hashchange', 'popstate']) window.addEventListener(type, note, { capture: true, passive: true });
    }
    const clip = value => value.length > cfg.maxText ? value.slice(0, cfg.maxText - 1) + '…' : value;
    const allOf = (node, live) => norm(live && typeof node.innerText === 'string' ? node.innerText : node.textContent);
    const textOf = (node, live) => clip(allOf(node, live));
    const describe = el => {
      const out = { tag: el.tagName ? el.tagName.toLowerCase() : '#node' };
      const role = el.getAttribute && el.getAttribute('role');
      if (role) out.role = role;
      const label = el.getAttribute && el.getAttribute('aria-label');
      if (label) out.label = clip(norm(label));
      return out;
    };
    // Only plain CSS can be re-resolved inside the page; refs and Playwright-only
    // selectors stay bound to the element they first matched.
    let selector = null;
    if (cfg.target && !cfg.ref) {
      try { document.querySelectorAll(cfg.target); selector = cfg.target; } catch (_) {}
    }
    const resolve = () => {
      if (!cfg.target) return document.body || document.documentElement;
      if (!selector) return null;
      const found = document.querySelectorAll(selector);
      return found.length === 1 ? found[0] : null;
    };
    const target = root || resolve();
    if (!target) return { error: 'target not found' };
    let matcher = null;
    if (cfg.match) {
      // `/home/music` has the shape of `/regex/flags` too. Known letters are flags, one or two with an
      // unknown letter are a slip, and anything longer is a path.
      const shape = /^\/([\s\S]+)\/([a-z]*)$/i.exec(cfg.match);
      const unknown = shape && /[^gimsuvy]/.exec(shape[2]);
      if (unknown && shape[2].length < 3) {
        return { error: `unknown flag ${unknown[0]} in --match ${cfg.match}; to look for it as plain text, leave out the first /` };
      }
      const literal = unknown ? null : shape;
      if (literal) {
        let re;
        try { re = new RegExp(literal[1], literal[2]); }
        catch (error) { return { error: `invalid --match regex: ${error.message}` }; }
        // With `g` or `y`, test() would start the next text where it stopped in this one.
        matcher = text => { re.lastIndex = 0; return re.test(text); };
      } else {
        const needle = cfg.match.toLowerCase();
        matcher = text => text.toLowerCase().includes(needle);
      }
    }
    const on = new Set(cfg.on);
    const options = { subtree: true, childList: on.has('added') || on.has('removed') || on.has('text') };
    if (on.has('text')) { options.characterData = true; options.characterDataOldValue = true; }
    if (cfg.staysMs) options.childList = options.characterData = true;  // to see when it ends
    if (on.has('attr')) {
      options.attributes = true;
      options.attributeOldValue = true;
      if (cfg.attributes) options.attributeFilter = cfg.attributes;
    }
    // --key: items are identified by an attribute, so a row the page removes and adds
    // back (virtualised lists, re-renders) is recognised instead of reported again.
    const keyAttr = cfg.key || null;
    const keySel = keyAttr
      ? `[${window.CSS && CSS.escape ? CSS.escape(keyAttr) : keyAttr.replace(/[^A-Za-z0-9_-]/g, c => '\\' + c)}]`
      : null;
    if (keyAttr) {
      // A recycled row gets a new id without being added again.
      options.attributes = true;
      if (!on.has('attr')) options.attributeFilter = [keyAttr];
      else if (options.attributeFilter && !options.attributeFilter.includes(keyAttr)) {
        options.attributeFilter = [...options.attributeFilter, keyAttr];
      }
    }
    const reportAttr = name => on.has('attr') && (!cfg.attributes || cfg.attributes.includes(name));
    const listener = {
      name: cfg.name, instance: cfg.instance, config: cfg, queue: [], seq: cfg.seq || 0, dropped: 0,
      lastAt: 0, startedAt: Date.now(), target: describe(target), node: target,
      reattached: 0, detachedAt: 0, dead: false, observer: null, timer: null,
      nodes: new Map(), refresh: el => textOf(el, true)
    };
    // In a chat, someone may write while the agent is answering. The item with the words
    // the agent typed is its own. Once that one is found, others from that moment are not.
    listener.judge = items => {
      const news = items.filter(item => item.kind === 'added' && item.key != null);
      const typed = item => state.said.filter(said => said.at <= item.at + 50).pop();
      const own = new Set();
      for (const item of news) {
        const said = typed(item);
        if (!said) continue;
        const shown = words(item.text);
        if ([...said.words].filter(word => shown.has(word)).length < said.words.size * 0.6) continue;
        if (!said.sentAt) said.sentAt = item.at;
        own.add(item);
      }
      return items.map(item => {
        const said = news.includes(item) && !own.has(item) && typed(item);
        return said && said.sentAt && item.at < said.sentAt + 10000 ? Object.assign({}, item, { others: true }) : item;
      });
    };
    // For --reload: all of the text, whether it matches, and why the page must not be loaded again now.
    listener.read = () => allOf(listener.node, true).slice(0, cfg.maxPage);
    listener.heldUp = () => {
      const left = field => field.isConnected && (typeof field.value === 'string' ? field.value : field.innerText || '').trim();
      if (Date.now() - state.typedAt < 10000 || [...state.touched].some(left)) return 'somebody typed in the page';
      const leaving = document.createEvent('BeforeUnloadEvent');
      leaving.initEvent('beforeunload', false, true);
      window.dispatchEvent(leaving);
      return leaving.defaultPrevented || leaving.returnValue ? 'the page asks before it lets anybody leave' : '';
    };
    const lastText = new WeakMap();
    let shadowRoots = new WeakSet();
    let shadowCount = 0;
    const enqueue = item => {
      item.seq = ++listener.seq;
      item.at = Date.now();
      listener.queue.push(item);
      listener.lastAt = item.at;
      if (listener.queue.length > cfg.maxQueue) {
        const gone = listener.queue.shift();
        listener.nodes.delete(gone.seq);
        listener.dropped += 1;
      }
      return item;
    };
    // --stays: a match is held back here until its place in the page has matched for that long.
    // Every place counts by itself, so a clock next to it or another row changes nothing.
    const held = [];
    const isFor = (hold, item, el) => hold.el === el && hold.item.attr === item.attr && hold.item.key === item.key;
    const shows = ({ item, el }) => matcher(item.kind === 'attr' ? clip(el.getAttribute(item.attr) || '') : textOf(el, true));
    // The way down to `el`, as child numbers: from its row (--key) or from the watched element.
    const wayTo = (el, item) => {
      const way = [], start = item.key == null ? listener.node : el.closest(keySel);
      for (let node = el; node && node !== start; node = parentOf(node)) {
        way.unshift(node.parentNode ? [...node.parentNode.children].indexOf(node) : 'shadow');
      }
      return way;
    };
    const follow = (start, way) => way.reduce((node, step) => node && (step === 'shadow' ? node.shadowRoot : node.children[step]), start);
    // Pages often draw a part again. Then the new element in the same place carries on with the count.
    const placeNow = ({ el, item, way }, isNew) => {
      if (item.key != null) {
        const row = el.isConnected && el.closest(keySel);
        if (row && row.getAttribute(keyAttr) === item.key) return el;
        return follow(keyedIn(listener.node).find(other => other.getAttribute(keyAttr) === item.key), way);
      }
      if (el.isConnected) return el;
      const next = isNew && follow(listener.node, way);
      return next && isNew(next) ? next : null;
    };
    // `isNew` says which elements came with the last change, and `isMoved` which ones may have moved in it.
    listener.review = (isNew, isMoved) => {
      if (listener.dead) return;
      const attached = listener.node.isConnected;
      for (const hold of [...held]) {
        const el = attached && placeNow(hold, isNew);
        const double = el && el !== hold.el && held.some(other => isFor(other, hold.item, el));
        // What the page removed is over. Only a row (--key) and the watched element itself can come back.
        if (double || (attached && !el && hold.item.key == null)) { held.splice(held.indexOf(hold), 1); continue; }
        if (el && (el !== hold.el || (isMoved && isMoved(el)))) { hold.el = el; hold.way = wayTo(el, hold.item); }
        if (!el || !shows(hold)) { hold.since = 0; hold.told = false; continue; }
        if (!hold.since) hold.since = Date.now();
        if (hold.told || Date.now() - hold.since < cfg.staysMs) continue;
        hold.told = true;
        const now = { since: hold.since, text: textOf(el, true) };
        if (hold.item.kind === 'attr') now.after = clip(el.getAttribute(hold.item.attr) || '');
        enqueue(Object.assign({}, hold.item, now));
      }
    };
    // Is the match in `el` only there because of these places inside it?
    const isOnlyFrom = (places, el) => {
      const texts = [];
      const walk = node => {
        if (node.nodeType === 3) texts.push(node.data);
        else if (!places.includes(node)) node.childNodes.forEach(walk);
      };
      walk(el);
      return !matcher(norm(texts.join('')));
    };
    const holdBack = (item, el) => {
      if (item.kind === 'removed') return;
      const known = held.find(other => isFor(other, item, el));
      if (known) { known.item = item; return; }
      if (item.kind !== 'attr') {
        // The same words can be news twice: as their own element, and as the part around it.
        const counting = held.filter(other => other.since && other.item.kind !== 'attr').map(other => other.el);
        const inside = counting.filter(other => within(other, new Set([el])));
        if (inside.length && isOnlyFrom(inside, el)) return;
        if (counting.some(other => within(el, new Set([other])) && isOnlyFrom([el], other))) return;
      }
      held.push({ item, el, since: Date.now(), told: false, way: wayTo(el, item) });
      if (held.length <= cfg.maxQueue) return;
      const spare = held.findIndex(other => !other.since || other.told);
      if (spare < 0) listener.dropped += 1;
      held.splice(Math.max(spare, 0), 1);
    };
    const push = (item, el) => {
      const subject = item.kind === 'attr' ? (item.after == null ? '' : item.after) : item.text;
      if (matcher && !matcher(subject)) return null;
      if (!cfg.staysMs) return enqueue(item);
      holdBack(item, el);
      return null;
    };
    const seen = new Set();
    const remember = value => {
      seen.add(value);
      if (seen.size > cfg.maxKeys) seen.delete(seen.values().next().value);
    };
    // Keyed elements in a subtree, in document order, then those inside open shadow roots.
    const keyedIn = start => {
      const out = [];
      if (!keySel || !start || !start.querySelectorAll) return out;
      if (start.nodeType === 1 && start.hasAttribute(keyAttr)) out.push(start);
      out.push(...start.querySelectorAll(keySel));
      if (cfg.shadow && shadowCount) {
        const stack = [start];
        let budget = 20000;
        while (stack.length && budget-- > 0) {
          const node = stack.pop();
          if (node.shadowRoot) { out.push(...node.shadowRoot.querySelectorAll(keySel)); stack.push(node.shadowRoot); }
          const children = node.children;
          if (children) for (let i = 0; i < children.length; i++) stack.push(children[i]);
        }
      }
      return out;
    };
    // Rows already on the page, or inside a replacement container, are not news.
    const seed = node => { for (const el of keyedIn(node)) remember(el.getAttribute(keyAttr)); };
    // Walk up through shadow roots to their hosts.
    const parentOf = node => node.parentNode || node.host || null;
    const within = (node, set) => {
      for (let parent = parentOf(node); parent; parent = parentOf(parent)) if (set.has(parent)) return true;
      return false;
    };
    const watchShadows = start => {
      if (!cfg.shadow) return;
      const stack = [start];
      let budget = 20000;
      while (stack.length && budget-- > 0) {
        const node = stack.pop();
        const shadow = node.shadowRoot;
        if (shadow && !shadowRoots.has(shadow)) {
          shadowRoots.add(shadow);
          shadowCount += 1;
          listener.observer.observe(shadow, options);
          stack.push(shadow);
        }
        const children = node.children;
        if (children) for (let i = 0; i < children.length; i++) stack.push(children[i]);
      }
    };
    const tally = items => {
      const counts = new Map();
      for (const item of items) counts.set(item.text, (counts.get(item.text) || 0) + 1);
      return counts;
    };
    const take = (counts, text) => {
      const left = counts.get(text) || 0;
      if (left > 0) { counts.set(text, left - 1); return false; }
      return true;
    };
    const onRecords = records => {
      const added = new Set(), removed = new Set(), changed = new Map(), rekeyed = new Set();
      const isPoint = node => node?.ownerDocument?.[Symbol.for('browser-sense.point')]?.hosts?.has(node);
      if (held.length && listener.node.isConnected) {  // otherwise heal() looks for its replacement first
        const lists = records.filter(record => record.type === 'childList');
        const drawn = new Set(lists.flatMap(record => [...record.addedNodes]));
        const parents = new Set(lists.map(record => record.target));
        listener.review(node => drawn.has(node) || within(node, drawn), node => within(node, parents));
      }
      const delta = (el, before, after) => {
        if (!el || el.nodeType !== 1) return;
        const entry = changed.get(el) || { before: '', after: '' };
        entry.before += before; entry.after += after;
        changed.set(el, entry);
      };
      for (const record of records) {
        if (isPoint(record.target)) continue;
        if (record.type === 'childList') {
          for (const node of record.addedNodes) {
            if (isPoint(node)) continue;
            if (node.nodeType === 1) added.add(node);
            else if (node.nodeType === 3) delta(record.target, '', node.data);
          }
          for (const node of record.removedNodes) {
            if (isPoint(node)) continue;
            if (node.nodeType === 1) removed.add(node);
            else if (node.nodeType === 3) delta(record.target, node.data, '');
          }
        } else if (record.type === 'characterData') {
          delta(record.target.parentElement, record.oldValue || '', record.target.data);
        } else if (record.type === 'attributes') {
          if (keyAttr && record.attributeName === keyAttr) rekeyed.add(record.target);
          if (!reportAttr(record.attributeName)) continue;
          const after = record.target.getAttribute(record.attributeName);
          if (after === record.oldValue) continue;
          push(Object.assign({
            kind: 'attr', attr: record.attributeName,
            before: record.oldValue == null ? null : clip(record.oldValue),
            after: after == null ? null : clip(after),
            text: textOf(record.target, true)
          }, describe(record.target)), record.target);
        }
      }
      for (const node of added) if (node.isConnected) watchShadows(node);
      const keep = node => !SKIP.has(node.tagName);
      const addedTop = [...added]
        .filter(node => node.isConnected && !removed.has(node) && keep(node) && !within(node, added))
        .map(node => ({ node, text: textOf(node, true) }))
        .filter(item => item.text);
      const removedTop = [...removed]
        .filter(node => !added.has(node) && keep(node) && !within(node, removed))
        .map(node => ({ node, text: textOf(node, false) }))
        .filter(item => item.text);
      // A remove and an add with the same text in one batch is a re-render, not news.
      const addedCounts = tally(addedTop), removedCounts = tally(removedTop);
      const cancelAdded = new Map(), cancelRemoved = new Map();
      for (const [text, count] of addedCounts) {
        if (removedCounts.has(text)) {
          const both = Math.min(count, removedCounts.get(text));
          cancelAdded.set(text, both); cancelRemoved.set(text, both);
        }
      }
      if (on.has('added') && keyAttr) {
        // Items are the outermost keyed elements; an id nested inside one (a quoted
        // message, say) belongs to that item.
        const outer = el => {
          const up = el.parentElement && el.parentElement.closest(keySel);
          return !up || !listener.node.contains(up);
        };
        const fresh = [];
        const consider = el => {
          const value = el.getAttribute(keyAttr);
          if (value != null && outer(el) && !seen.has(value) && !fresh.some(item => item.value === value)) fresh.push({ el, value });
        };
        for (const node of added) if (node.isConnected && !within(node, added)) keyedIn(node).forEach(consider);
        for (const el of rekeyed) if (el.isConnected) consider(el);
        if (fresh.length) {
          // --new-at: an unseen id above (or below) rows already seen is older history
          // the page loaded, e.g. while someone scrolls; remember it without reporting.
          let first = -1, last = -1, position = null;
          if (cfg.newAt) {
            const ordered = keyedIn(listener.node).filter(outer);
            position = new Map(ordered.map((el, index) => [el, index]));
            ordered.forEach((el, index) => {
              if (!seen.has(el.getAttribute(keyAttr))) return;
              if (first < 0) first = index;
              last = index;
            });
          }
          for (const { el, value } of fresh) {
            remember(value);
            const index = position ? position.get(el) : undefined;
            if (index !== undefined && first >= 0 && (cfg.newAt === 'end' ? index < last : index > first)) continue;
            const item = push(Object.assign({ kind: 'added', key: value, text: textOf(el, true) }, describe(el)), el);
            if (item) listener.nodes.set(item.seq, el);
          }
        }
      } else if (on.has('added')) {
        for (const item of addedTop) if (take(cancelAdded, item.text)) push(Object.assign({ kind: 'added', text: item.text }, describe(item.node)), item.node);
      }
      if (on.has('removed')) {
        for (const item of removedTop) if (take(cancelRemoved, item.text)) push(Object.assign({ kind: 'removed', text: item.text }, describe(item.node)), item.node);
      }
      if (on.has('text')) {
        for (const [el, entry] of changed) {
          if (!el.isConnected || !keep(el) || added.has(el) || within(el, added)) continue;
          // A recycled row's new content belongs to the item it now shows, not an edit.
          if (rekeyed.has(el) || within(el, rekeyed)) continue;
          if (norm(entry.before) === norm(entry.after)) continue;
          const text = textOf(el, true);
          const before = lastText.get(el);
          if (before === text) continue;
          lastText.set(el, text);
          const item = Object.assign({ kind: 'text', text }, describe(el));
          if (before !== undefined) item.before = before;
          const owner = keySel && el.closest ? el.closest(keySel) : null;
          if (owner) item.key = owner.getAttribute(keyAttr);
          push(item, el);
        }
      }
    };
    const attach = node => { listener.observer.observe(node, options); watchShadows(node); };
    listener.dispose = () => {
      try { listener.observer.disconnect(); } catch (_) {}
      try { if (listener.guard) listener.guard.disconnect(); } catch (_) {}
      if (listener.timer) clearInterval(listener.timer);
      listener.timer = null;
    };
    // Apps often replace a whole container (switching chats, re-rendering a list).
    // Follow the selector to the new element instead of watching a detached one.
    listener.heal = () => {
      if (listener.dead) return 'lost';
      if (listener.node.isConnected) { listener.detachedAt = 0; return 'ok'; }
      if (!listener.detachedAt) listener.detachedAt = Date.now();
      const replacement = resolve();
      if (!replacement) {
        if (cfg.target && !selector) { listener.dead = true; listener.dispose(); return 'lost'; }
        listener.review();
        return 'waiting';
      }
      const pending = listener.observer.takeRecords();
      if (pending.length) onRecords(pending);
      listener.observer.disconnect();
      shadowRoots = new WeakSet();
      listener.node = replacement;
      listener.target = describe(replacement);
      attach(replacement);
      seed(replacement);
      listener.reattached += 1;
      listener.detachedAt = 0;
      listener.review(() => true, () => true);
      return 'ok';
    };
    listener.observer = new MutationObserver(onRecords);
    attach(target);
    seed(target);
    if (cfg.target) {
      // Notice a replaced target at once, before the app adds new content to it.
      // Content already inside a replacement (e.g. an opened conversation) is not news.
      listener.guard = new MutationObserver(() => {
        if (!listener.node.isConnected) { try { listener.heal(); } catch (_) {} }
      });
      listener.guard.observe(document.documentElement, { childList: true, subtree: true });
    }
    listener.timer = setInterval(() => { try { listener.heal(); listener.review(); } catch (_) {} }, 1000);
    state.listeners[cfg.name] = listener;
    return {
      replaced: Boolean(previous), target: listener.target, url: location.href,
      follows: Boolean(selector) || !cfg.target, known: seen.size,
      ...(cfg.reload ? { all: listener.read(), matches: !matcher || matcher(listener.read()) } : {})
    };
  } catch (error) {
    return { error: String(error && error.message || error) };
  }
}
"""

PROBE_JS = r"""
([names, cursors]) => {
  const state = window.__pwListen;
  if (!state || !state.listeners) return [];
  return Object.values(state.listeners)
    .filter(l => !names || names.includes(l.name))
    .map(l => {
      let health = 'ok';
      try { if (typeof l.heal === 'function') health = l.heal(); } catch (_) {}
      try { if (typeof l.review === 'function') l.review(); } catch (_) {}
      // Changes up to the adapter's cursor were delivered; only now drop them.
      const cursor = cursors && cursors[l.name];
      if (cursor && cursor.instance === l.instance) {
        while (l.queue.length && l.queue[0].seq <= cursor.seq) {
          const gone = l.queue.shift();
          if (l.nodes) l.nodes.delete(gone.seq);
        }
      }
      return {
        name: l.name, instance: l.instance, pending: l.queue.length,
        firstAt: l.queue.length ? l.queue[0].at : null, lastAt: l.lastAt, dropped: l.dropped,
        debounceMs: l.config.debounceMs, target: l.target, on: l.config.on, match: l.config.match || null,
        url: location.href, health, detachedMs: l.detachedAt ? Date.now() - l.detachedAt : 0,
        reattached: l.reattached || 0
      };
    });
}
"""

_SHARED_NODE_JS = r"""
  const sleep = ms => typeof setTimeout === 'function'
    ? new Promise(resolve => setTimeout(resolve, ms))
    : page.waitForTimeout(ms);
  const PROBE = __PROBE__;
  const TRANSIENT = /Execution context was destroyed|navigat|has been closed|detached|Target closed/i;
  const probe = async (names, cursors) => {
    const found = [];
    let unsure = false;
    const pages = page.context().pages();
    for (let tab = 0; tab < pages.length; tab++) {
      const p = pages[tab];
      if (p.isClosed()) continue;
      try {
        for (const item of await p.evaluate(PROBE, [names, cursors])) found.push(Object.assign(item, { tab, page: p }));
      } catch (error) {
        if (TRANSIENT.test(String(error && error.message || error))) unsure = true;
      }
    }
    return { found, unsure };
  };
  const plain = ({ page: _page, ...rest }) => rest;
  // Lets the cursor show that the agent is listening, and when it heard something.
  const show = (found, detail) => Promise.all([...new Set(found.map(f => f.page))].map(p =>
    p.evaluate(detail => { window.dispatchEvent(new CustomEvent('pw-cursor', { detail })); }, detail).catch(() => {})));
""".replace("__PROBE__", PROBE_JS.strip())


# Many pages draw themselves only after they have loaded. With --reload, the text of the target counts
# once it has stayed the same for a moment. Without a single target it is null.
_SETTLED_JS = r"""
  const settled = async tab => {
    await tab.waitForLoadState('networkidle', { timeout: 8000 }).catch(() => {});
    const target = tab.locator(cfg.target || 'body');
    const read = () => target.evaluate(node => (node.innerText || node.textContent || '').replace(/\s+/g, ' ').trim(), null, { timeout: 1000 });
    const end = Date.now() + 10000;
    let text = null, since = 0;
    while (Date.now() < end && !(text && Date.now() - since >= cfg.quietMs)) {
      const now = await target.count().then(count => count === 1 ? read() : null).catch(() => null);
      if (now !== text) { text = now; since = Date.now(); }
      await sleep(150);
    }
    return text;
  };
"""


def _target_selector_js() -> str:
    return "/^(?:f\\d+)?e\\d+$/.test(cfg.target) ? `aria-ref=${cfg.target}` : cfg.target"


def install_code(config: dict[str, object]) -> str:
    encoded = json.dumps(config, separators=(",", ":"))
    return f"""async page => {{
  const cfg = {encoded};
{_SHARED_NODE_JS}{_SETTLED_JS}
  if (cfg.reload) await settled(page);
  let handle = null;
  if (cfg.target) {{
    const locator = page.locator({_target_selector_js()});
    const count = await locator.count();
    if (count !== 1) return {{ status: 'error', error: count === 0
      ? 'target not found; take a fresh snapshot and use its ref'
      : `target is ambiguous (${{count}} matches); use a snapshot ref or a unique selector` }};
    handle = await locator.elementHandle();
    if ((await handle.ownerFrame()) !== page.mainFrame()) {{
      return {{ status: 'error', error: 'listeners work in the main frame only; this target is inside an iframe' }};
    }}
  }}
  const result = await page.evaluate({INSTALL_JS.strip()}, [handle, cfg]);
  if (result.error) return {{ status: 'error', error: result.error }};
  return Object.assign({{ status: 'listening', tab: page.context().pages().indexOf(page) }}, result);
}}"""


def poll_code(config: dict[str, object]) -> str:
    encoded = json.dumps(config, separators=(",", ":"))
    return f"""async page => {{
  const cfg = {encoded};
{_SHARED_NODE_JS}
  const names = cfg.expect.map(e => e.name);
  const cursors = Object.fromEntries(cfg.expect.map(e => [e.name, {{ instance: e.instance, seq: e.cursor || 0 }}]));
  const expected = f => cfg.expect.some(e => e.name === f.name && e.instance === f.instance);
  const deadline = Date.now() + cfg.roundMs;
  const hardDeadline = deadline + cfg.debounceCapMs + 2000;
  let shown = false;
  for (;;) {{
    // The person wrote a note: that comes first, and the adapter delivers it.
    if (Date.now() >= hardDeadline || page.context().__pwNote) return {{ status: 'idle' }};
    const {{ found, unsure }} = await probe(names, cursors);
    const live = found.filter(expected);
    if (!shown) {{
      shown = true;
      await show(live, {{ phase: 'begin', kind: 'listen', ms: cfg.roundMs + 2500 }});
    }}
    const ready = live.filter(f => f.pending > 0).sort((a, b) => a.firstAt - b.firstAt);
    if (ready.length) {{
      const f = ready[0];
      try {{
        const capAt = Date.now() + f.debounceMs + cfg.debounceCapMs;
        while (f.debounceMs > 0 && Date.now() < capAt) {{
          const quiet = await f.page.evaluate(n => {{
            const l = window.__pwListen && window.__pwListen.listeners[n];
            return l ? Date.now() - l.lastAt : -1;
          }}, f.name);
          if (quiet < 0 || quiet >= f.debounceMs) break;
          await sleep(Math.min(f.debounceMs - quiet, cfg.pollMs) + 5);
        }}
        // Peek only. The adapter advances its cursor after printing, so a killed
        // `next` (or this round outliving it) never loses a change.
        const batch = await f.page.evaluate(([n, max]) => {{
          const l = window.__pwListen && window.__pwListen.listeners[n];
          if (!l) return null;
          // Keyed items are read again now: a page may fill a row in after adding it.
          const items = l.queue.slice(0, max).map(item => {{
            const node = l.nodes && l.nodes.get(item.seq);
            if (!node || !node.isConnected || typeof l.refresh !== 'function') return item;
            const text = l.refresh(node);
            return text ? Object.assign({{}}, item, {{ text }}) : item;
          }});
          return {{
            items: typeof l.judge === 'function' ? l.judge(items) : items,
            hands: (window.__pwListen.hands || null), pending: Math.max(0, l.queue.length - max),
            dropped: l.dropped, reattached: l.reattached || 0, instance: l.instance
          }};
        }}, [f.name, cfg.maxItems]);
        if (batch) {{
          await show([f], {{ phase: 'finish', kind: 'listen' }});
          const otherPending = live.filter(o => o !== f).reduce((sum, o) => sum + o.pending, 0);
          return Object.assign({{ status: 'items', listener: f.name, tab: f.tab, url: f.page.url(), otherPending }}, batch);
        }}
      }} catch (error) {{
        if (!TRANSIENT.test(String(error && error.message || error))) throw error;
      }}
      continue;
    }}
    // Queued changes are delivered first; only then is a listener reported lost.
    const lost = [];
    for (const e of cfg.expect) {{
      const f = live.find(item => item.name === e.name);
      if (!f) {{ if (!unsure) lost.push({{ name: e.name, reason: 'page_changed' }}); continue; }}
      if (f.health === 'lost' || (f.health === 'waiting' && f.detachedMs >= cfg.targetGraceMs)) {{
        lost.push({{ name: e.name, reason: 'target_removed' }});
      }}
    }}
    if (lost.length) return {{ status: 'lost', lost }};
    if (Date.now() >= deadline) return {{ status: 'idle' }};
    await sleep(cfg.pollMs);
  }}
}}"""


def reload_code(config: dict[str, object]) -> str:
    """Load the page again, wait until it has settled, and listen to the new one."""
    encoded = json.dumps(config, separators=(",", ":"))
    return f"""async page => {{
  const cfg = {encoded};
{_SHARED_NODE_JS}{_SETTLED_JS}
  const lost = reason => ({{ status: 'lost', lost: [{{ name: cfg.name, reason }}] }});
  const {{ found, unsure }} = await probe([cfg.name], {{}});
  const live = found.find(f => f.instance === cfg.instance);
  let tab = live && live.page;
  let before = null, fresh = false;
  if (live) {{
    const now = await tab.evaluate(name => {{
      const listener = window.__pwListen.listeners[name];
      return {{ heldUp: listener.heldUp(), before: listener.read() }};
    }}, cfg.name).catch(() => null);
    if (!now || now.heldUp) return {{ status: 'held_up', why: now ? now.heldUp : 'the page does not answer' }};
    before = now.before;
  }} else {{
    // The last load failed, or somebody stopped it halfway, so the listener is gone. Is its page still there?
    // Chrome also loads an error page again by itself.
    tab = page.context().pages().find(p => p.__pwReload && p.__pwReload.id === cfg.instance
      && [p.__pwReload.url, 'chrome-error://chromewebdata/'].includes(p.url()));
    if (!tab) return unsure ? {{ status: 'held_up', why: 'the page is still loading' }} : lost('page_changed');
    fresh = await tab.evaluate(ms => {{
      const [load] = performance.getEntriesByType('navigation');
      return location.protocol !== 'chrome-error:' && performance.now() < ms && !(load.responseStatus >= 500 || load.responseStatus === 429);
    }}, cfg.reloadMs).catch(() => false);
  }}
  const failed = async why => {{
    await tab.evaluate(() => window.stop()).catch(() => {{}});
    return {{ status: 'failed', why, before }};
  }};
  if (!fresh) try {{
    if (live) tab.__pwReload = {{ id: cfg.instance, url: tab.url() }};
    // As in `pw reload`: never send a form a second time.
    await tab.evaluate(() => {{ History.prototype.replaceState.call(history, history.state, ''); }});
    const answer = await tab.reload({{ waitUntil: 'domcontentloaded', timeout: 20000 }});
    if (answer && (answer.status() >= 500 || answer.status() === 429)) return failed('the website answered ' + answer.status());
  }} catch (error) {{
    return failed(String(error && error.message || error).split('\\n')[0]);
  }}
  if (await settled(tab) === null) return lost('target_removed');
  try {{
    const handle = cfg.target ? await tab.locator(cfg.target).elementHandle({{ timeout: 2000 }}) : null;
    const result = await tab.evaluate({INSTALL_JS.strip()}, [handle, cfg]);
    if (result.error) return lost('target_removed');
    tab.__pwReload = null;
    return {{ status: 'reloaded', before, text: result.all, matches: result.matches, url: tab.url(),
      tab: page.context().pages().indexOf(tab) }};
  }} catch (error) {{
    return failed(String(error && error.message || error).split('\\n')[0]);
  }}
}}"""


def excerpt(text: str, other: str | None) -> str:
    """At most MAX_TEXT letters. In a long text, those around the first difference."""
    if len(text) <= MAX_TEXT:
        return text
    same = 0 if other is None else next((at for at, (one, two) in enumerate(zip(text, other)) if one != two),
                                        min(len(text), len(other)))
    start = max(0, min(same - 40, len(text) - MAX_TEXT + 1))
    part = text[start:start + MAX_TEXT - 2]
    return ("…" if start else "") + part + ("…" if start + len(part) < len(text) else "")


def list_code(cursors: dict[str, dict] | None = None) -> str:
    encoded = json.dumps(cursors or {})
    return f"""async page => {{
  const cursors = {encoded};
{_SHARED_NODE_JS}
  const {{ found, unsure }} = await probe(null, cursors);
  return {{ status: 'ok', unsure, current: page.context().pages().indexOf(page), listeners: found.map(plain) }};
}}"""


def stop_code(names: list[str] | None) -> str:
    encoded = json.dumps(names)
    return f"""async page => {{
  const names = {encoded};
  const stopped = [];
  for (const p of page.context().pages()) {{
    if (p.isClosed()) continue;
    try {{
      stopped.push(...await p.evaluate(names => {{
        const state = window.__pwListen;
        if (!state || !state.listeners) return [];
        const removed = [];
        for (const name of Object.keys(state.listeners)) {{
          if (names && !names.includes(name)) continue;
          const l = state.listeners[name];
          try {{ if (typeof l.dispose === 'function') l.dispose(); else l.observer.disconnect(); }} catch (_) {{}}
          delete state.listeners[name];
          removed.push(name);
        }}
        return removed;
      }}, names));
    }} catch (_) {{}}
  }}
  return {{ status: 'stopped', stopped }};
}}"""


# --------------------------------------------------------------------------
# Running


def _iso(ms: float | None) -> str | None:
    if ms is None:
        return None
    moment = dt.datetime.fromtimestamp(ms / 1000, tz=dt.timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _emit(payload: dict[str, object]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def parse_reply(stdout: str) -> dict:
    """Read run-code's JSON result, tolerating notices printed before it."""
    text = stdout.strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
    if not isinstance(payload, dict):
        raise ValueError("run-code did not return a JSON object")
    return payload


def _call(bridge: Bridge, code: str) -> dict:
    result = bridge.run_code(code)
    stdout = getattr(result, "stdout", "") or ""
    stderr = (getattr(result, "stderr", "") or "").strip()
    if getattr(result, "returncode", 1) != 0:
        raise ListenError(bridge.redact(stderr or stdout.strip() or "Playwright run-code failed."))
    try:
        return parse_reply(stdout)
    except ValueError as exc:
        lines = stdout.strip().splitlines()
        first = bridge.redact(lines[0] if lines else stderr or "no output")
        raise ListenError(f"Unexpected run-code output: {first[:200]}") from exc


def _require_open(bridge: Bridge) -> None:
    if not bridge.is_open():
        raise ListenError(
            f"Browser session {bridge.session!r} is not open. Open the page with `pw open <url>` first."
        )


def _start(options: argparse.Namespace, bridge: Bridge) -> int:
    if options.attributes and "attr" not in options.on:
        raise ListenError("--attributes only applies with --on attr (or --on any).")
    if options.new_at and not options.key:
        raise ListenError("--new-at only applies with --key.")
    on = list(options.on)
    if options.stays is not None and on == ["removed"]:
        raise ListenError("--stays only applies to what is in the page, so --on must include added, text or attr.")
    if options.key:
        if "added" not in on:
            raise ListenError("--key reports new items, so --on must include added.")
        # A list that recycles rows removes ones that still exist, so removals are not news.
        on = [kind for kind in on if kind != "removed"]
    others = {name: entry for name, entry in load_registry(bridge.root, bridge.session).items()
              if entry.get("state") == "active" and name != options.name
              and (options.reload is not None or entry.get("reload_ms"))}
    if others:
        print(f"Error: --reload needs a browser without other listeners, and there is {', '.join(sorted(others))}. "
              "Stop it with `pw listen stop <name>`, or use a second browser: `pw --session=<another-name> open <url>`.",
              file=sys.stderr)
        return EXIT_USAGE
    _require_open(bridge)
    config = {
        "name": options.name,
        "instance": uuid.uuid4().hex[:12],
        "target": options.target,
        "ref": bool(options.target and REF_RE.fullmatch(options.target)),
        "on": on,
        "match": options.match,
        "attributes": options.attributes,
        "debounceMs": int(options.debounce * 1000),
        "maxQueue": MAX_QUEUE,
        "maxText": MAX_TEXT,
        "shadow": True,
        "key": options.key,
        "newAt": options.new_at,
        "maxKeys": MAX_KEYS,
    }
    if options.stays is not None:
        config["staysMs"] = int(options.stays * 1000)
    if options.reload is not None:
        config.update(reload=True, maxPage=MAX_PAGE, quietMs=max(QUIET_MS, int(options.debounce * 1000)))
    with bridge.lock():
        reply = _call(bridge, install_code(config))
        if reply.get("status") != "listening":
            raise ListenError(str(reply.get("error") or "Listener could not be started."))
        registry = load_registry(bridge.root, bridge.session)
        registry[options.name] = {
            "instance": config["instance"],
            "target": options.target,
            "on": on,
            "match": options.match,
            "key": options.key,
            "new_at": options.new_at,
            "debounce_ms": config["debounceMs"],
            "started_at": _iso(time.time() * 1000),
            "url": reply.get("url"),
            "follows": bool(reply.get("follows")),
            "state": "active",
            "cursor": 0,
            "dropped_seen": 0,
        }
        if options.stays is not None:
            registry[options.name]["stays_ms"] = int(options.stays * 1000)
        if options.reload is not None:
            registry[options.name].update(
                reload_ms=int(options.reload * 1000),
                last_text=str(reply.get("all") or ""),
                next_reload_at=int((time.time() + options.reload) * 1000),
            )
        save_registry(bridge.root, bridge.session, registry)
    started: dict[str, object] = {
        "status": "listening",
        "listener": options.name,
        "target": options.target or "page",
        "element": reply.get("target"),
        "follows_replacement": bool(reply.get("follows")),
        "on": on,
        "match": options.match,
        "debounce_ms": config["debounceMs"],
        "url": reply.get("url"),
        "tab": reply.get("tab"),
        "replaced": bool(reply.get("replaced")),
    }
    if options.key:
        # `known` lets the agent check the attribute exists: 0 on a full list means a wrong --key.
        started.update(key=options.key, new_at=options.new_at, known=int(reply.get("known") or 0))
    if options.stays is not None:
        started["stays_ms"] = int(options.stays * 1000)
    if options.reload is not None:
        started["reload_ms"] = int(options.reload * 1000)
    _emit(started)
    return EXIT_EVENT


def _item(raw: dict) -> dict:
    item = {key: raw[key] for key in ITEM_FIELDS if key in raw}
    item["at"] = _iso(raw.get("at"))
    if raw.get("since"):
        item["since"] = _iso(raw["since"])
    return item


def build_event(reply: dict, items: list[dict], skipped_self: int) -> dict:
    first = items[0]
    event: dict[str, object] = {
        "status": "event",
        "listener": reply.get("listener"),
        "kind": first.get("kind"),
        "text": first.get("text", ""),
    }
    for field in ("key", "tag", "role", "label", "attr", "before", "after"):
        if field in first:
            event[field] = first[field]
    event.update({
        "count": len(items),
        "seq": items[-1].get("seq"),
        "at": _iso(first.get("at")),
        "url": reply.get("url"),
        "tab": reply.get("tab"),
        "pending": int(reply.get("pending") or 0) + int(reply.get("otherPending") or 0),
        "dropped": int(reply.get("dropped") or 0),
        "skipped_self": skipped_self,
    })
    if first.get("since"):
        event["since"] = _iso(first["since"])
    if reply.get("reattached"):
        event["reattached"] = int(reply["reattached"])
    if len(items) > 1:
        event["items"] = [_item(raw) for raw in items]
    return event


def lost_event(entries: list[dict[str, str]]) -> dict[str, object]:
    first = entries[0]
    reason = first.get("reason", "page_changed")
    payload: dict[str, object] = {
        "status": "lost",
        "listener": first.get("name"),
        "reason": reason,
        "hint": LOST_HINTS.get(reason, LOST_HINTS["page_changed"]),
    }
    if len(entries) > 1:
        payload["lost"] = [{"listener": e.get("name"), "reason": e.get("reason")} for e in entries]
    return payload


def _expectations(registry: dict[str, dict], name: str | None) -> list[dict[str, str]]:
    entries = {key: value for key, value in registry.items() if value.get("state") == "active"}
    if name is not None:
        entries = {name: entries[name]} if name in entries else {}
    return [{"name": key, "instance": value.get("instance", ""), "cursor": int(value.get("cursor") or 0)}
            for key, value in entries.items()]


def _cursors(registry: dict[str, dict]) -> dict[str, dict]:
    return {name: {"instance": entry.get("instance", ""), "seq": int(entry.get("cursor") or 0)}
            for name, entry in registry.items()}


def consume(reply: dict, entry: dict, windows: list[list[int]] | None) -> tuple[list[dict], int, int, int, int]:
    """Split a peeked batch: (deliverable, skipped_self, new_cursor, dropped_total, dropped_new)."""
    cursor = int(entry.get("cursor") or 0)
    items = [item for item in reply.get("items", [])
             if isinstance(item, dict) and int(item.get("seq") or 0) > cursor]
    new_cursor = max([cursor, *(int(item.get("seq") or 0) for item in items)])
    if windows is None:
        kept = items
    else:
        windows = windows_on_page(windows, reply.get("hands"))
        # `since`: with --stays it is news that it stayed that way, also after the agent's own click.
        kept = [item for item in items
                if item.get("others") or item.get("since") or not is_self(float(item.get("at") or 0), windows)]
    dropped_total = int(reply.get("dropped") or 0)
    dropped_new = max(0, dropped_total - int(entry.get("dropped_seen") or 0))
    return kept, len(items) - len(kept), new_cursor, dropped_total, dropped_new


def _next(options: argparse.Namespace, bridge: Bridge) -> int:
    registry = load_registry(bridge.root, bridge.session)
    if options.name is not None:
        entry = registry.get(options.name)
        if entry is None:
            names = ", ".join(sorted(registry)) or "none"
            raise ListenError(f"No listener named {options.name!r} (listeners: {names}). "
                              "Start one with `pw listen start [target] --name NAME`.")
        if entry.get("state") != "active":
            reason = entry.get("lost_reason", "page_changed")
            raise ListenError(f"Listener {options.name!r} was lost ({reason}). "
                              "Start it again with `pw listen start`.")
    elif bridge.mail.on_screen() and (not registry or bridge.mail.card() and not _expectations(registry, None)):
        return _wait_for_note(options, bridge)
    elif not _expectations(registry, None):
        raise ListenError("No active listeners. Start one with `pw listen start [target] --name NAME`.")
    _require_open(bridge)
    with bridge.mail.doing("listening"):
        return _wait(options, bridge)


def _timed_out(name: str | None, started: float, skipped_self: int = 0, held_up: str | None = None) -> int:
    _emit({
        "status": "timeout",
        "listener": name,
        "waited_s": round(time.monotonic() - started, 1),
        "skipped_self": skipped_self,
        **({"not_reloaded": held_up} if held_up else {}),
    })
    return EXIT_TIMEOUT


def _wait_for_note(options: argparse.Namespace, bridge: Bridge) -> int:
    """Nothing on the page is listened to, but the person can still write."""
    print("No listener is running, so this waits only for what the person writes or presses in the page.", file=sys.stderr)
    started = time.monotonic()
    with bridge.mail.doing("listening"):
        while True:
            with bridge.lock():
                if bridge.mail.deliver():
                    return EXIT_EVENT
                if lost := bridge.mail.lost_card():
                    _emit(lost)
                    return EXIT_LOST
            if not bridge.mail.on_screen():
                _emit(lost_event([{"name": None, "reason": "closed"}]))
                return EXIT_LOST
            if options.timeout is not None and time.monotonic() - started >= options.timeout:
                return _timed_out(None, started)
            while not bridge.mail.unread() and not bridge.mail.card_is_gone() and bridge.mail.on_screen() and (
                    options.timeout is None or time.monotonic() - started < options.timeout):
                time.sleep(LOOK_SECONDS)


def _reload(name: str, registry: dict[str, dict], bridge: Bridge) -> int | None:
    """Load the page of a --reload listener again. An exit code if that is news, otherwise None."""
    entry = registry[name]
    now = time.time() * 1000
    was_failed = bool(entry.get("load_failed"))
    entry.update(load_failed=True)  # until it is done: whoever is stopped here can carry on
    save_registry(bridge.root, bridge.session, registry)
    reply = _call(bridge, reload_code({
        "name": name,
        "instance": entry.get("instance", ""),
        "target": entry.get("target"),
        "ref": False,
        "on": entry.get("on"),
        "match": entry.get("match"),
        "attributes": None,
        "debounceMs": int(entry.get("debounce_ms") or 0),
        "maxQueue": MAX_QUEUE,
        "maxText": MAX_TEXT,
        "maxPage": MAX_PAGE,
        "maxKeys": MAX_KEYS,
        "shadow": True,
        "reload": True,
        "reloadMs": entry["reload_ms"],
        "seq": int(entry.get("cursor") or 0),
        "quietMs": max(QUIET_MS, int(entry.get("debounce_ms") or 0)),
    }))
    status = reply.get("status")
    if status == "lost":
        entry.update(state="lost", lost_reason=reply["lost"][0]["reason"])
        save_registry(bridge.root, bridge.session, registry)
        _emit(lost_event(reply["lost"]))
        return EXIT_LOST
    if status == "held_up":
        entry.update(held_up=reply.get("why"), next_reload_at=int(now + HELD_UP_SECONDS * 1000), load_failed=was_failed)
        save_registry(bridge.root, bridge.session, registry)
        return None
    # Without `last_text`, something was heard since. Then what was there right before is the measure.
    before = entry.get("last_text") if entry.get("last_text") is not None else reply.get("before")
    entry.update(next_reload_at=int(now + entry["reload_ms"]), load_failed=status == "failed",
                 held_up=reply.get("why"), last_text=before)
    news = False
    if status == "reloaded":
        text = str(reply.get("text") or "")
        news = text != before and bool(reply.get("matches"))
        if news:
            entry["cursor"] = int(entry.get("cursor") or 0) + 1
            _emit({
                "status": "event",
                "listener": name,
                "kind": "reload",
                "text": excerpt(text, before),
                "before": None if before is None else excerpt(before, text),
                "count": 1,
                "seq": entry["cursor"],
                "at": _iso(time.time() * 1000),
                "url": reply.get("url"),
                "tab": reply.get("tab"),
                "pending": 0,
                "dropped": 0,
                "skipped_self": 0,
            })
        entry.update(last_text=text, dropped_seen=0)
    save_registry(bridge.root, bridge.session, registry)  # after printing: a kill before this repeats it
    return EXIT_EVENT if news else None


def _wait(options: argparse.Namespace, bridge: Bridge) -> int:
    started = time.monotonic()
    deadline = None if options.timeout is None else started + options.timeout
    skipped_self = 0
    failures = 0
    rounds = 0
    held_up = None
    while True:
        # Checked first so every path back to the top honours --timeout. "Nothing happened" is
        # only true after a look that worked, so a failed one is repeated first.
        if rounds and not failures and deadline is not None and time.monotonic() >= deadline:
            return _timed_out(options.name, started, skipped_self, held_up)
        rounds += 1
        now = time.monotonic()
        round_seconds = ROUND_SECONDS if deadline is None else max(0.2, min(ROUND_SECONDS, deadline - now))
        failure: ListenError | None = None
        reply: dict | None = None
        with bridge.lock():
            if bridge.mail.deliver():
                return EXIT_EVENT
            if lost := bridge.mail.lost_card():
                _emit(lost)
                return EXIT_LOST
            registry = load_registry(bridge.root, bridge.session)
            expect = _expectations(registry, options.name)
            if not expect:
                if not bridge.is_open():
                    raise ListenError(f"Browser session {bridge.session!r} closed while waiting.")
                _emit(lost_event([{"name": options.name, "reason": "stopped"}]))
                return EXIT_LOST
            reloading = next((registry[item["name"]] for item in expect if registry[item["name"]].get("reload_ms")), None)
            if reloading and reloading.get("load_failed"):  # there is no listener in the page until it loads again
                if not bridge.is_open():
                    raise ListenError(f"Browser session {bridge.session!r} closed while waiting.")
                time.sleep(min(round_seconds, 1.0))
                reply = {"status": "idle"}
            else:
                try:
                    reply = _call(bridge, poll_code({
                        "expect": expect,
                        "roundMs": int(round_seconds * 1000),
                        "pollMs": POLL_MS,
                        "debounceCapMs": DEBOUNCE_CAP_MS,
                        "targetGraceMs": TARGET_GRACE_MS,
                        "maxItems": MAX_ITEMS,
                    }))
                except ListenError as exc:
                    failure = exc
            if reply is not None and reply.get("status") == "lost":
                lost = [item for item in reply.get("lost", [])
                        if isinstance(item, dict) and item.get("name") in registry]
                for item in lost:
                    registry[item["name"]].update(state="lost", lost_reason=item.get("reason", "page_changed"))
                save_registry(bridge.root, bridge.session, registry)
                if lost:
                    _emit(lost_event(lost))
                    return EXIT_LOST
                continue
            if reply is not None and reply.get("status") == "items":
                entry = registry.get(str(reply.get("listener")))
                if entry is None or entry.get("instance") != reply.get("instance"):
                    continue  # Replaced or stopped meanwhile; look again.
                windows = None if options.include_self else load_actions(bridge.root, bridge.session)
                kept, skipped, new_cursor, dropped_total, dropped_new = consume(reply, entry, windows)
                skipped_self += skipped
                if kept:
                    _emit(build_event(dict(reply, dropped=dropped_new), kept, skipped_self))
                # Recorded only after printing: a kill before this line repeats the
                # batch on the next call instead of losing it.
                entry.update(cursor=new_cursor)
                if entry.get("reload_ms"):
                    entry["last_text"] = None  # the page changed by itself, so the next load is compared with that
                if kept:
                    entry.update(dropped_seen=dropped_total)
                save_registry(bridge.root, bridge.session, registry)
                if kept:
                    return EXIT_EVENT
                continue
            if failure is None and reloading and time.time() * 1000 >= int(reloading.get("next_reload_at") or 0):
                try:
                    done = _reload(expect[0]["name"], registry, bridge)
                except ListenError as exc:
                    failure = exc
                else:
                    if done is not None:
                        return done
            if reloading and reloading.get("held_up") != held_up:
                held_up = reloading.get("held_up")
                if held_up:
                    print(f"Not reloaded: {held_up}. Trying again.", file=sys.stderr, flush=True)
        if failure is not None:
            # One failed round during a long wait is survivable; a closed browser is not.
            if not bridge.is_open():
                raise ListenError(f"Browser session {bridge.session!r} closed while waiting.")
            failures += 1
            if failures >= RUN_CODE_ATTEMPTS:
                raise failure
            time.sleep(RETRY_SECONDS)
            continue
        failures = 0
        time.sleep(ROUND_GAP_SECONDS)


def _list(bridge: Bridge) -> int:
    _require_open(bridge)
    with bridge.lock():
        registry = load_registry(bridge.root, bridge.session)
        reply = _call(bridge, list_code(_cursors(registry)))
        live = {item.get("name"): item for item in reply.get("listeners", [])
                if item.get("name") in registry
                and item.get("instance") == registry[item.get("name")].get("instance")}
        rows = []
        changed = False
        for name, entry in sorted(registry.items()):
            item = live.get(name)
            if entry.get("state") == "active" and not reply.get("unsure"):
                if item is None and not entry.get("load_failed"):
                    entry.update(state="lost", lost_reason="page_changed")
                    changed = True
                elif item is not None and item.get("health") == "lost" and not item.get("pending"):  # What it heard is read first.
                    entry.update(state="lost", lost_reason="target_removed")
                    changed = True
            row = {
                "listener": name,
                "state": entry.get("state"),
                "target": entry.get("target") or "page",
                "on": entry.get("on"),
                "match": entry.get("match"),
                "debounce_ms": entry.get("debounce_ms"),
                "started_at": entry.get("started_at"),
            }
            if entry.get("key"):
                row.update(key=entry["key"], new_at=entry.get("new_at"))
            if entry.get("stays_ms") is not None:
                row["stays_ms"] = entry["stays_ms"]
            if entry.get("reload_ms"):
                row["reload_ms"] = entry["reload_ms"]
                if entry.get("held_up"):
                    row["not_reloaded"] = entry["held_up"]
            if entry.get("lost_reason"):
                row["lost_reason"] = entry["lost_reason"]
            if item is not None:
                dropped = max(0, int(item.get("dropped") or 0) - int(entry.get("dropped_seen") or 0))
                row.update({"url": item.get("url"), "tab": item.get("tab"), "health": item.get("health"),
                            "pending": item.get("pending"), "dropped": dropped,
                            "reattached": item.get("reattached", 0)})
            else:
                row["url"] = entry.get("url")
            rows.append(row)
        if changed:
            save_registry(bridge.root, bridge.session, registry)
    _emit({"status": "ok", "listeners": rows})
    return EXIT_EVENT


def live_listeners(bridge: Bridge, any_tab: bool) -> list[str]:
    """Names of the listeners that work or hold unread changes, in the current tab or in any. Call it under the session lock.

    A page that cannot be asked keeps its listeners: ending one by mistake loses what it heard.
    """
    registry = load_registry(bridge.root, bridge.session)
    started = sorted(item["name"] for item in _expectations(registry, None))
    if not started:
        return []
    try:
        reply = _call(bridge, list_code(_cursors(registry)))
    except ListenError:
        return started if bridge.is_open() else []
    if reply.get("unsure"):
        return started
    return sorted(item["name"] for item in reply.get("listeners", [])
                  if item.get("instance") == registry.get(item.get("name"), {}).get("instance")
                  and (item.get("health") != "lost" or item.get("pending")) and (any_tab or item.get("tab") == reply.get("current")))


def forget(root: Path, session: str) -> None:
    """The browser is closed: its listeners are gone."""
    _registry_path(root, session).unlink(missing_ok=True)
    _actions_path(root, session).unlink(missing_ok=True)


def _stop(options: argparse.Namespace, bridge: Bridge) -> int:
    if bool(options.name) == bool(options.all):
        raise ListenError("Use `pw listen stop NAME` or `pw listen stop --all`.")
    names = None if options.all else [options.name]
    _require_open(bridge)
    with bridge.lock():
        registry = load_registry(bridge.root, bridge.session)
        if names and names[0] not in registry:
            raise ListenError(f"No listener named {names[0]!r}.")
        reply = _call(bridge, stop_code(names))
        removed = sorted(registry) if names is None else names
        for name in removed:
            registry.pop(name, None)
        save_registry(bridge.root, bridge.session, registry)
        if not registry:
            _actions_path(bridge.root, bridge.session).unlink(missing_ok=True)
    _emit({"status": "stopped", "listeners": removed,
           "removed_from_page": sorted(set(reply.get("stopped", [])))})
    return EXIT_EVENT


def main(args: list[str], bridge: Bridge) -> int:
    cli = parser()
    raw_args = [arg for arg in args if arg != "--json"]
    options = cli.parse_args(raw_args)
    if options.action == "start":
        if options.stays is not None and not options.match:
            cli.error("--stays requires --match")
        if options.reload is not None:
            min_reload = _min_reload_seconds()
            if options.reload < min_reload:
                cli.error(f"--reload must be at least {min_reload:g}s")
            if options.stays is not None:
                cli.error("--reload cannot be used with --stays")
            if options.key:
                cli.error("--reload cannot be used with --key")
            if options.target and REF_RE.fullmatch(options.target):
                cli.error("--reload needs a CSS selector, because a reload makes refs such as e12 useless")
            if any(arg == "--on" or arg.startswith("--on=") for arg in raw_args):
                cli.error("--reload cannot be used with --on")
    try:
        if options.action == "start":
            return _start(options, bridge)
        if options.action == "next":
            return _next(options, bridge)
        if options.action == "list":
            return _list(bridge)
        return _stop(options, bridge)
    except ListenError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_ERROR
