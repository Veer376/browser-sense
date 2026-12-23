"""Regression tests for the public-repository preflight signatures."""

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_publication.py"
SPEC = importlib.util.spec_from_file_location("check_publication", SCRIPT)
publication = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publication)


class PublicationSignatureTests(unittest.TestCase):
    def assert_detected(self, value: str, category: str) -> None:
        self.assertIn(category, publication.content_issues(value.encode("utf-8")))

    def test_detects_fine_grained_github_tokens(self):
        token = "github_" + "pat_" + "A" * 40
        self.assert_detected(token, "GitHub credential")

    def test_keeps_detecting_legacy_github_tokens(self):
        token = "gh" + "p_" + "A" * 32
        self.assert_detected(token, "GitHub credential")

    def test_detects_windows_home_paths(self):
        separator = "\\"
        path = "C:" + separator + "Users" + separator + "developer" + separator
        self.assert_detected(path, "developer home path")

    def test_detects_json_escaped_windows_home_paths(self):
        separator = "\\" * 2
        path = "C:" + separator + "Users" + separator + "developer" + separator
        self.assert_detected(path, "developer home path")

    def test_web_addresses_and_short_mentions_are_fine(self):
        for text in ("https://api.example.com/users/somebody/repos", "tokens start with github_pat_",
                     "C:" + "\\Users\\<you>\\x", "C:" + "\\Program Files\\x"):
            with self.subTest(text=text):
                self.assertEqual(publication.content_issues(text.encode("utf-8")), [])

    def test_results_contain_categories_not_credential_values(self):
        token = "github_" + "pat_" + "B" * 40
        findings = publication.content_issues(token.encode("utf-8"))
        self.assertEqual(findings, ["GitHub credential"])
        self.assertNotIn(token, findings)


if __name__ == "__main__":
    unittest.main()
