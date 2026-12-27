"""Draw a labeled ring without changing the website's own elements."""

import argparse
import json


def parse_args(args: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="pw point", description="Show or clear a labeled ring in the current tab.")
    parser.add_argument("target", nargs="?", help="snapshot ref or unique selector")
    parser.add_argument("text", nargs="?", help="plain-text label")
    parser.add_argument("--clear", action="store_true", help="remove the ring and label")
    options = parser.parse_args(args)
    if options.clear:
        if options.target is not None:
            parser.error("--clear takes no target or text")
    elif not options.target or not options.text or not options.text.strip():
        parser.error("provide a target and label, or use --clear")
    return options


DRAW = r"""
(target, text) => {
  const key = Symbol.for('browser-sense.point');
  const state = document[key] ??= { hosts: new WeakSet(), clear: null };
  const host = document.createElement('div');
  host.setAttribute('data-pw-point', '');
  host.setAttribute('aria-hidden', 'true');
  for (const [name, value] of Object.entries({
    all: 'initial', display: 'block', position: 'fixed', inset: '0',
    'pointer-events': 'none', 'z-index': '2147483647'
  })) host.style.setProperty(name, value, 'important');
  const shadow = host.attachShadow({ mode: 'closed' });
  const ring = document.createElement('div');
  ring.setAttribute('part', 'ring');
  Object.assign(ring.style, {
    position: 'fixed', boxSizing: 'border-box', border: '3px solid #7c3aed',
    borderRadius: '8px', boxShadow: '0 0 0 1px white'
  });
  const label = document.createElement('div');
  label.setAttribute('part', 'label');
  label.textContent = text;
  Object.assign(label.style, {
    position: 'fixed', boxSizing: 'border-box', maxWidth: 'min(280px, calc(100vw - 16px))',
    padding: '6px 10px', borderRadius: '6px', background: '#4c1d95', color: '#fff',
    font: '14px/1.4 system-ui, sans-serif', whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'
  });
  shadow.append(ring, label);
  state.hosts.add(host);
  document.documentElement.append(host);

  const padding = 4, gap = 8;
  let pending = null;
  function layout() {
    pending = null;
    if (!target.isConnected || !host.isConnected) { clear(); return; }
    const box = target.getBoundingClientRect();
    const width = document.documentElement.clientWidth, height = document.documentElement.clientHeight;
    const visible = box.width > 0 && box.height > 0 && box.bottom > 0 && box.right > 0
      && box.left < width && box.top < height && getComputedStyle(target).visibility === 'visible';
    ring.style.visibility = label.style.visibility = visible ? 'visible' : 'hidden';
    if (!visible) return;
    Object.assign(ring.style, {
      left: (box.left - padding) + 'px', top: (box.top - padding) + 'px',
      width: (box.width + padding * 2) + 'px', height: (box.height + padding * 2) + 'px'
    });
    const labelWidth = label.offsetWidth, labelHeight = label.offsetHeight;
    let left = box.right + padding + gap, top = box.top;
    if (left + labelWidth + gap > width) {
      left = box.left - padding - gap - labelWidth;
      if (left < gap) {
        left = box.left;
        top = box.bottom + padding + gap;
        if (top + labelHeight + gap > height) top = box.top - padding - gap - labelHeight;
      }
    }
    label.style.left = Math.max(gap, Math.min(left, width - labelWidth - gap)) + 'px';
    label.style.top = Math.max(gap, Math.min(top, height - labelHeight - gap)) + 'px';
  }
  const schedule = () => {
    if (pending === null) pending = requestAnimationFrame(layout);
  };
  const observer = new ResizeObserver(schedule);
  function clear() {
    observer.disconnect();
    window.removeEventListener('scroll', schedule, true);
    window.removeEventListener('resize', schedule);
    if (pending !== null) cancelAnimationFrame(pending);
    host.remove();
    if (state.clear === clear) state.clear = null;
  }
  state.clear = clear;
  window.addEventListener('scroll', schedule, { capture: true, passive: true });
  window.addEventListener('resize', schedule);
  observer.observe(target);
  observer.observe(document.documentElement);
  layout();
}
"""


def code(options: argparse.Namespace) -> str:
    config = json.dumps(vars(options), separators=(",", ":"))
    return ("async page => { const config = " + config + ";\n" + r"""
  let target;
  if (!config.clear) {
    const selector = /^(?:f\d+)?e\d+$/.test(config.target) ? 'aria-ref=' + config.target : config.target;
    target = page.locator(selector);
    const count = await target.count();
    if (count !== 1) throw new Error(count ? 'target is ambiguous (' + count + ' matches)' : 'target not found');
  }
  await Promise.all(page.frames().map(async frame => {
    try { await frame.evaluate(() => document[Symbol.for('browser-sense.point')]?.clear?.()); }
    catch (error) { if (!frame.isDetached()) throw error; }
  }));
  if (target) await target.evaluate(""" + DRAW + r""", config.text);
  return { status: config.clear ? 'cleared' : 'pointed' };
}""")
