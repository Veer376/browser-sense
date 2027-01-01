"""`pw notes` and `pw say`: the person writes to the agent in the page, and the agent answers there.

The mail is a folder with one file per message. `pw-guide.cjs`, in the browser's background
process, is its other side and describes the files. A note counts as read only after it was printed,
so a command that is stopped halfway repeats it and never loses it.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

import pw_system as system

EXIT_NOTE_FIRST = 4
SAY_LIMIT = 400
EARLIER = 5  # notes that `pw notes` can repeat
LOOK_SECONDS = 0.3
# The agent waits while the person writes: until they stop for this long, and not forever.
PAUSE_SECONDS = 8.0
PATIENCE_SECONDS = 60.0
# Besides everything that clicks or types: these change something the person may be writing about.
ALSO_ACTS = frozenset(("run-code", "close", "tab-new", "tab-close", "dialog-accept", "dialog-dismiss", "point", "card"))


class Mail:
    """One session's mail, seen from the agent's side."""

    def __init__(self, root: Path, session: str):
        self.folder = root / "notes" / session

    def _read(self, path: Path) -> dict:
        try:
            content = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return content if isinstance(content, dict) else {}

    def _write(self, name: str, content: dict) -> None:
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        system.write_private(self.folder / name, json.dumps(content, ensure_ascii=False))

    def on_screen(self) -> bool:
        """Whether a browser shows the chat right now."""
        process = self._read(self.folder / "browser.json").get("pid")
        return isinstance(process, int) and process > 0 and system.running(process)

    def _notes(self, kind: str) -> list[tuple[Path, dict]]:
        try:
            files = sorted(self.folder.glob(f"{kind}-*.json"))
        except OSError:
            return []
        notes = [(path, self._read(path)) for path in files]
        return [(path, note) for path, note in notes if isinstance(note.get("text"), str)]

    def unread(self) -> list[tuple[Path, dict]]:
        return self._notes("in")

    def earlier(self) -> list[dict]:
        """The last notes that were printed before, perhaps by a wait whose output nobody looked at."""
        return self._for_the_agent([note for _path, note in self._notes("read")])

    def _for_the_agent(self, notes: list[dict]) -> list[dict]:
        order = self._read(self.folder / "tabs.json").get("order")
        return [_written(note, order if isinstance(order, list) else None) for note in notes]

    def deliver(self) -> bool:
        """Print what the person wrote, then mark it as read. False if there is nothing."""
        unread = self.unread()
        if not unread:
            return False
        notes = self._for_the_agent([note for _path, note in unread])
        said: dict = {"status": "note", "notes": notes}
        if len(notes) == 1 and "card" in notes[0]:
            said = {"status": "closed" if notes[0].pop("closed", False) else "press", **notes[0]}
        print(json.dumps(said, ensure_ascii=False), flush=True)
        for path, _note in unread:
            with contextlib.suppress(OSError):
                system.replace(path, self.folder / f"read{path.name[2:]}")
        for path, _note in self._notes("read")[:-EARLIER]:
            path.unlink(missing_ok=True)
        return True

    @contextlib.contextmanager
    def doing(self, what: str):
        """Let the chat say what the agent does: "listening" or "waiting"."""
        if not self.on_screen():
            yield
            return
        name = f"agent-{os.getpid()}.json"
        with contextlib.suppress(OSError):
            self._write(name, {"doing": what})
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                (self.folder / name).unlink()

    def _writing(self) -> bool:
        try:
            return time.time() - (self.folder / "typing").stat().st_mtime < PAUSE_SECONDS
        except OSError:
            return False

    def person_first(self) -> str:
        """Before the agent acts, let the person finish. Returns what has to come first, or nothing."""
        if self._writing() and self.on_screen():
            deadline = time.monotonic() + PATIENCE_SECONDS
            with self.doing("waiting"):
                while self._writing() and not self.unread():
                    if time.monotonic() >= deadline:
                        return "The person is still writing to you in the page. Wait for it: `pw listen next --timeout 5m`."
                    time.sleep(LOOK_SECONDS)
        return "The person wrote to you in the page. Read it: `pw notes`." if self.unread() else ""

    def stopped(self) -> int | None:
        """Whether the browser stopped the last command to let the person go first, and after how many steps."""
        path = self.folder / "stopped.json"
        if not path.exists():
            return None
        acted = self._read(path).get("acted")
        path.unlink(missing_ok=True)
        return acted if isinstance(acted, int) else 0

    def say(self, text: str) -> None:
        self._write(f"out-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}.json", {"text": text})

    def asking(self) -> bool:
        owner = self._read(self.folder / "ask.json").get("pid")
        return isinstance(owner, int) and owner > 0 and system.running(owner)

    def ask(self, text: str, choices: list[str], timeout: float | None, lock) -> int:
        """Publish under the session lock, then let other commands run while we wait.

        What the person writes without having seen the question is no answer. It comes first, as a note."""
        question = self.folder / "ask.json"
        token = uuid.uuid4().hex
        reply = self.folder / f"answer-{token}.json"
        with lock:
            if not self.on_screen():
                print("Error: no visible browser window. Ask in the chat.", file=sys.stderr)
                return 1
            if self.asking():
                print("Error: another pw ask is already waiting.", file=sys.stderr)
                return 1
            self.person_first()
            if self.deliver():
                return 0
            deadline = None if timeout is None else time.monotonic() + timeout
            self._write(question.name, {"id": token, "pid": os.getpid(), "text": text, "choices": choices,
                                        "until": None if timeout is None else (time.time() + timeout) * 1000})
        try:
            with self.doing("listening"):
                while True:
                    left = LOOK_SECONDS if deadline is None else deadline - time.monotonic()
                    if left <= 0:
                        question.unlink(missing_ok=True)  # first, so that an answer comes either now or never
                    answer = self._read(reply).get("text")
                    if isinstance(answer, str):
                        print(json.dumps({"status": "answer", "answer": answer}, ensure_ascii=False))
                        return 0
                    if self.deliver():
                        return 0
                    if left <= 0:
                        print(json.dumps({"status": "timeout"}))
                        return 124
                    if not self.on_screen() or self._read(question).get("id") != token:
                        print("Error: the question is no longer on screen.", file=sys.stderr)
                        return 1
                    time.sleep(min(left, LOOK_SECONDS))
        finally:
            if self._read(question).get("id") == token:
                question.unlink(missing_ok=True)
            reply.unlink(missing_ok=True)

    # -- the agent's own buttons (pw_card.py) ----------------------------

    def card(self) -> dict:
        """The card that is on the page now, or nothing."""
        card = self._read(self.folder / "card.json")
        return card if card and self.card_state(card.get("id")) == "shown" else {}

    def card_state(self, card_id: str | None) -> str | None:
        state = self._read(self.folder / "card-state.json")
        return state.get("state") if card_id and state.get("id") == card_id else None

    def show_card(self, card: dict) -> None:
        self._write("card.json", card)

    def clear_card(self) -> None:
        for name in ("card.json", "card-state.json"):
            (self.folder / name).unlink(missing_ok=True)

    def card_is_gone(self) -> bool:
        return self.card_state(self._read(self.folder / "card.json").get("id")) == "gone"

    def lost_card(self) -> dict | None:
        """Nobody can press a card any more when its place has left the page. Says so once."""
        if not self.card_is_gone():
            return None
        card = self._read(self.folder / "card.json")
        self.clear_card()
        return {"status": "lost", "card": card.get("name"), "reason": "gone",
                "hint": "What the card was next to has left the page. Look at the page, and show a new card if you still need one."}

    # -- the agent's tabs in the person's own Chrome (pw-tidy.cjs) --------

    def keep_tabs(self) -> None:
        self._write("keep", {})

    def went_quiet(self) -> dict:
        """Says once that the tabs have closed by themselves, and where the agent was."""
        quiet = self._read(self.folder / "quiet.json")
        (self.folder / "quiet.json").unlink(missing_ok=True)
        return quiet

    def forget(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


def _written(note: dict, order: list | None) -> dict:
    """What the agent gets. `order` are the pages that are open now, by tab, or None if nobody knows."""
    pressed = isinstance(note.get("card"), str)
    written = {key: note[key] for key in ("card", "button", "input", "closed") if key in note} if pressed else {"text": note["text"]}
    with contextlib.suppress(KeyError, TypeError, ValueError, OverflowError):
        moment = dt.datetime.fromtimestamp(note["at"] / 1000, tz=dt.timezone.utc)
        written["at"] = moment.isoformat(timespec="seconds").replace("+00:00", "Z")
    page = note.get("page")
    if isinstance(page, str) and order != [page]:  # with a single tab there is nothing to say
        if order is not None:
            written["tab"] = order.index(page) if page in order else None
        if isinstance(note.get("url"), str):
            written["url"] = note["url"]
    elif isinstance(note.get("tab"), int):  # from a browser that was opened before an update
        written["tab"] = note["tab"]
    return written


def acts(command: str, interactions: frozenset[str]) -> bool:
    return command in interactions or command in ALSO_ACTS


def notes_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        prog="pw notes", description="Read what the person wrote to you in the page. Reading marks it as read."
    )


def say_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pw say", description="Answer the person in the page, in a sentence or two.")
    parser.add_argument("text", nargs="+")
    return parser


def notes(args: list[str], mail: Mail) -> int:
    notes_parser().parse_args([arg for arg in args if arg != "--json"])
    if not mail.deliver():
        earlier = mail.earlier()
        print(json.dumps({"status": "none", "notes": [], **({"earlier": earlier} if earlier else {})}, ensure_ascii=False))
    return 0


def _say_args(args: list[str]) -> list[str]:
    """Keep flags before `--`; the rest is text, even when it starts with a minus."""
    flags: list[str] = []
    text: list[str] = []
    for index, arg in enumerate(args):
        if arg == "--":
            text.extend(args[index + 1 :])
            break
        if arg in {"-h", "--help"}:
            flags.append(arg)
        elif arg != "--json":
            text.append(arg)
    return [*flags, "--", *text] if text else flags


def say(args: list[str], mail: Mail) -> int:
    options = say_parser().parse_args(_say_args(args))
    text = " ".join(options.text).strip()
    if not text:
        print("Error: the message is empty.", file=sys.stderr)
        return 2
    if len(text) > SAY_LIMIT:
        print(f"Error: say something short, at most {SAY_LIMIT} characters. Longer answers belong in the chat.",
              file=sys.stderr)
        return 2
    if not mail.on_screen():
        print("Error: this browser has no window where the person could see it. Answer in the chat.", file=sys.stderr)
        return 1
    mail.say(text)
    print("Shown in the page.")
    return 0
