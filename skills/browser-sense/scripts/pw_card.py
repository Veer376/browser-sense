"""`pw card`: the agent's own buttons, next to something on the page.

The parts are ready-made: texts, buttons and one text field. An agent only names them. The card belongs to
the chat (`pw-guide.cjs`), so a website can neither read it nor press it, and a press arrives like a note.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from typing import Callable

import pw_notes as notes

LABEL_LIMIT = 80
MOST_BUTTONS = 8


def _words(limit: int):
    def check(value: str) -> str:
        value = value.strip()
        if not value or len(value) > limit:
            raise argparse.ArgumentTypeError(f"expected 1 to {limit} characters")
        return value
    return check


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="pw card", description="Put your own buttons next to something on the page. `pw listen next` hears a press.")
    root.add_argument("name", nargs="?", default="card", type=_words(40), help="comes back with a press (default: card)")
    root.add_argument("--at", metavar="TARGET", help="snapshot ref or unique selector; leave it out to change the card that is there")
    root.add_argument("--text", action="append", default=[], type=_words(notes.SAY_LIMIT), help="a paragraph (repeatable)")
    root.add_argument("--button", action="append", default=[], type=_words(LABEL_LIMIT), help="a button (repeatable); the first one stands out")
    root.add_argument("--input", type=_words(LABEL_LIMIT), metavar="HINT", help="a text field, with this hint in it")
    root.add_argument("--clear", action="store_true", help="remove the card")
    root.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    return root


def parse_args(args: list[str]) -> argparse.Namespace:
    root = parser()
    options = root.parse_args(args)
    if options.clear:
        if options.at or options.text or options.button or options.input:
            root.error("--clear takes no parts")
    elif not (options.text or options.button or options.input):
        root.error("give it at least one part: --text, --button or --input")
    if len(options.button) > MOST_BUTTONS or len(set(options.button)) < len(options.button):
        root.error(f"at most {MOST_BUTTONS} buttons, and no two with the same words")
    return options


# The chat waits for this event and answers with preventDefault(). It carries nothing that a website could use.
SHOW = r"""
async (target, name) => {
  if (window.top !== window) throw new Error('the target is inside a frame, and the card can only be next to something outside it');
  const box = target.getBoundingClientRect();
  if (!box.width || !box.height || target.checkVisibility?.({ visibilityProperty: true }) === false)
    throw new Error('target is not visible');
  if (target.scrollIntoViewIfNeeded) target.scrollIntoViewIfNeeded(); else target.scrollIntoView({ block: 'center' });
  for (let left = 25; left--; await new Promise(done => setTimeout(done, 200)))
    if (!target.dispatchEvent(new Event(name, { cancelable: true, composed: true }))) return true;
  return false;
}
"""


def code(target: str, event: str) -> str:
    return ("async page => { const config = " + json.dumps({"target": target, "event": event}) + ";\n" + r"""
  const selector = /^(?:f\d+)?e\d+$/.test(config.target) ? 'aria-ref=' + config.target : config.target;
  const target = page.locator(selector);
  const count = await target.count();
  if (count !== 1) throw new Error(count ? 'target is ambiguous (' + count + ' matches)' : 'target not found');
  return { shown: await target.evaluate(""" + SHOW + r""", config.event) };
}""")


def new(options: argparse.Namespace) -> dict:
    """What the chat gets. The event has a name that no website can know before."""
    token = uuid.uuid4().hex
    return {"id": token, "name": options.name, "event": f"pw-card-{token}" if options.at else None, "at": options.at,
            "parts": {"texts": options.text, "buttons": options.button, "input": options.input}}


# Why there is no card, by what the chat says about it.
PROBLEMS = {
    "locked": "This website keeps the chat out, and the card with it. Ask where you two usually talk.",
    "dialog": "A dialog of the website is open, and nothing outside it can be pressed. Ask with a message instead, or wait until it is closed.",
    "gone": "What the card was next to has left the page. Look at the page, then say where with --at.",
    None: "The card did not appear. Look whether the page has finished loading, then try again.",
}


def run(options: argparse.Namespace, mail: notes.Mail, run_code: Callable) -> int:
    if options.clear:
        mail.clear_card()
        print(json.dumps({"status": "cleared"}))
        return 0
    if not mail.on_screen():
        print("Error: this browser has no window where the person could see it. Ask in the chat.", file=sys.stderr)
        return 1
    if not options.at and not mail.card():
        print("Error: there is no card to change. Say where a new one goes with --at.", file=sys.stderr)
        return 1
    wanted = new(options)
    mail.show_card(wanted)
    if options.at:
        result = run_code(code(options.at, wanted["event"]))
        if result.returncode:
            mail.clear_card()
            sys.stdout.write(result.stdout)
            sys.stderr.write(result.stderr)
            return result.returncode
    end = time.monotonic() + 5
    while not (state := mail.card_state(wanted["id"])) and time.monotonic() < end:
        time.sleep(0.05)
    if state == "shown":
        print(json.dumps({"status": "shown", "card": options.name}, ensure_ascii=False))
        return 0
    mail.clear_card()
    print(f"Error: {PROBLEMS.get(state, PROBLEMS[None])}", file=sys.stderr)
    return 1
