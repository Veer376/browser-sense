"""`pw card` without a browser: its options, and what the agent hears."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import support

card, notes = support.pw.card, support.pw.notes


class CardTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.mail = notes.Mail(Path(scratch.name), "test")
        self.mail.folder.mkdir(parents=True)

    def put(self, name: str, content: dict) -> None:
        (self.mail.folder / name).write_text(json.dumps(content), encoding="utf-8")

    def run_card(self, *args: str, state: str | None = "shown", code: int = 0) -> tuple[int, str, str]:
        """The chat is played: it says `state` about each card that the command shows."""
        def run_code(_code: str) -> SimpleNamespace:
            self.answer(state)
            return SimpleNamespace(returncode=code, stdout="", stderr="target not found" if code else "")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = card.run(card.parse_args(list(args)), self.mail, run_code)
        return result, out.getvalue(), err.getvalue()

    def answer(self, state: str | None) -> None:
        shown = json.loads((self.mail.folder / "card.json").read_text(encoding="utf-8"))
        if state:
            self.put("card-state.json", {"id": shown["id"], "state": state})

    def test_options(self):
        options = card.parse_args(["draft", "--at", "#compose", "--text", " Ready? ", "--button", "Send it", "--button", "Shorter", "--input", "Or?"])
        self.assertEqual((options.name, options.at, options.text, options.button, options.input),
                         ("draft", "#compose", ["Ready?"], ["Send it", "Shorter"], "Or?"))
        for args in ([], ["draft"], ["--at", "#x"], ["--at", "#x", "--button", " "], ["--at", "#x", "--button", "a", "--button", "a"],
                     ["--at", "#x", *(part for n in range(9) for part in ("--button", str(n)))],
                     ["--clear", "--text", "no"], ["--at", "#x", "--button", "x" * 81]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                card.parse_args(args)
            self.assertEqual(stopped.exception.code, 2)

    def test_every_card_has_an_event_that_nobody_can_guess(self):
        options = argparse.Namespace(name="a", at="#x", text=[], button=["b"], input=None)
        one, two = card.new(options), card.new(options)
        self.assertNotEqual(one["event"], two["event"])
        self.assertGreater(len(one["event"]), 32)
        self.assertIn(json.dumps(one["event"]), card.code("#x", one["event"]))

    def test_it_needs_a_window_and_a_place(self):
        code, _, error = self.run_card("--at", "#x", "--button", "Yes")
        self.assertEqual(code, 1)
        self.assertIn("no window", error)
        self.put("browser.json", {"pid": os.getpid()})
        code, _, error = self.run_card("--button", "Yes")
        self.assertEqual(code, 1)
        self.assertIn("--at", error)

    def test_a_card_that_does_not_appear_is_an_error_and_leaves_nothing(self):
        self.put("browser.json", {"pid": os.getpid()})
        for state, code, word in (("dialog", 0, "dialog"), ("locked", 0, "keeps the chat out"), (None, 1, "target not found")):
            with self.subTest(state=state):
                result, _, error = self.run_card("--at", "#x", "--button", "Yes", state=state, code=code)
                self.assertEqual(result, 1)
                self.assertIn(word, error)
                self.assertFalse((self.mail.folder / "card.json").exists())

    def test_what_the_agent_hears(self):
        self.put("browser.json", {"pid": os.getpid()})
        self.assertEqual(self.run_card("draft", "--at", "#x", "--button", "Send it")[0], 0)
        self.assertEqual(self.mail.card()["name"], "draft")
        press = {"text": "Send it", "at": 1797925281100, "card": "draft", "button": "Send it", "input": ""}

        def delivered() -> dict:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertTrue(self.mail.deliver())
            return json.loads(out.getvalue())

        self.put("in-1797925281100-a.json", press)
        self.assertTrue(self.mail.person_first(), "a press has to be read before the next click")
        self.assertEqual(delivered(), {"status": "press", "card": "draft", "button": "Send it", "input": "", "at": "2026-12-22T07:41:21Z"})
        self.put("in-1797925281100-b.json", {"text": "", "at": 1797925281100, "card": "draft", "closed": True})
        self.assertEqual(delivered(), {"status": "closed", "card": "draft", "at": "2026-12-22T07:41:21Z"})
        self.put("in-1797925281100-c.json", press)
        self.put("in-1797925281200-d.json", {"text": "wait", "at": 1797925281200})
        both = delivered()
        self.assertEqual((both["status"], both["notes"][0]["button"], both["notes"][1]["text"]), ("note", "Send it", "wait"))

    def test_a_card_whose_place_is_gone_is_told_once(self):
        self.put("browser.json", {"pid": os.getpid()})
        self.run_card("draft", "--at", "#x", "--button", "Send it")
        self.assertIsNone(self.mail.lost_card())
        self.answer("gone")
        self.assertEqual(self.mail.lost_card()["card"], "draft")
        self.assertIsNone(self.mail.lost_card())


if __name__ == "__main__":
    unittest.main()
