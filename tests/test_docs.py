"""The references are read by agents, so a wrong command or a dead link in them is a bug."""

import importlib.util
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/browser-sense"
SCRIPTS = SKILL / "scripts"
SPEC = importlib.util.spec_from_file_location("pw_docs", SCRIPTS / "pw.py")
pw = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pw)

AGENT_DOCS = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md"))]
ALL_DOCS = [*AGENT_DOCS, *sorted(ROOT.glob("*.md")), *sorted(SCRIPTS.rglob("*.md"))]
FENCE = re.compile(r"```\w*\n(.*?)```", re.S)
# Playwright CLI 0.1.19 commands the references mention; `pw upstream --help` lists all of them.
UPSTREAM = set("""open close goto type click dblclick fill drag drop hover select upload check uncheck
snapshot find eval dialog-accept dialog-dismiss resize go-back go-forward reload press keydown keyup
screenshot pdf requests request console run-code""".split())
ADAPTER = {"setup", "doctor", "update", "pair", "unpair", "observe", "listen", "notes", "say", "ask", "card", "point", "replace", "diagnose", "upstream"}


class DocsTests(unittest.TestCase):
    def test_every_documented_command_exists(self):
        two_words = {first for first, _ in pw.ALIASES}
        for doc in AGENT_DOCS:
            text = doc.read_text(encoding="utf-8")
            code = "\n".join(FENCE.findall(text)) + "\n" + "\n".join(re.findall(r"`([^`\n]+)`", text))
            for match in re.finditer(r"(?:^|[\s(/])pw ((?:--?[\w-]+(?:=\S+)? )*)([a-z][a-z-]*)(?: ([a-z]+))?", code, re.M):
                command, second = match.group(2), match.group(3)
                with self.subTest(doc=doc.name, command=match.group(0).strip()):
                    if command in two_words:
                        self.assertIn((command, second), pw.ALIASES)
                    else:
                        self.assertIn(command, UPSTREAM | ADAPTER)

    def test_links_between_files_work(self):
        for doc in ALL_DOCS:
            text = FENCE.sub("", doc.read_text(encoding="utf-8"))
            for target in re.findall(r"(?:\]\(|src=\")([^)\"#]+)(?:#[\w-]+)?[)\"]", text):
                if "://" not in target:
                    with self.subTest(doc=doc.name, target=target):
                        self.assertTrue((doc.parent / target).exists(), "missing file")

    def test_links_to_headings_work(self):
        def slugs(path):
            headings = re.findall(r"^#+ (.+)$", FENCE.sub("", path.read_text(encoding="utf-8")), re.M)
            return {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}
        for doc in ALL_DOCS:
            for target, anchor in re.findall(r"\]\(([^)#]*)#([\w-]+)\)", doc.read_text(encoding="utf-8")):
                if "://" not in target:
                    with self.subTest(doc=doc.name, anchor=anchor):
                        self.assertIn(anchor, slugs(doc.parent / target if target else doc))

    def test_the_plugin_file_names_this_skill(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], SKILL.name)
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        self.assertTrue((ROOT / ".claude-plugin/icon.png").read_bytes().startswith(b"\x89PNG"))

    def test_skill_metadata_is_complete_and_short_enough_to_load(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        front = re.match(r"---\nname: (\S+)\ndescription: (.+)\n---\n", text)
        self.assertEqual(front.group(1), SKILL.name)
        self.assertLessEqual(len(front.group(2)), 1024)
        self.assertLess(len(text.split()), 900)

    def test_the_prompt_is_the_same_everywhere(self):
        prompt = re.search(r"```text\n(Install the browser-sense skill.*?)```",
                           (ROOT / "README.md").read_text(encoding="utf-8"), re.S).group(1).strip()
        website = (ROOT / "website/index.html").read_text(encoding="utf-8")
        self.assertIn(prompt, website)
        self.assertIn("references/setup.md", prompt)
        self.assertIn("outside your sandbox", prompt, "Codex cannot create ~/.agents inside its own")
        for page in [*(ROOT / "website/guides").glob("*/index.html"), ROOT / "website/llms.txt"]:
            with self.subTest(page=page.parent.name):
                self.assertIn(prompt, page.read_text(encoding="utf-8"))

    def test_people_hear_about_the_cookies_before_they_connect_their_chrome(self):
        setup = (SKILL / "references/setup.md").read_text(encoding="utf-8")
        card = setup[setup.index("Step 2 of 3"):setup.index("pw pair --install\n")]
        page = (ROOT / "website/setup/index.html").read_text(encoding="utf-8")
        before_the_steps = page[page.index('id="chrome"'):page.index('class="steps"')]
        for place, text in {"card": card, "page": before_the_steps}.items():
            with self.subTest(place=place):
                self.assertIn("sign-in cookies of this whole Chrome profile", text)
                self.assertRegex(text, r"\*\*skip\*\*|\"skip\"")

    def test_search_engines_can_find_every_page(self):
        base = "https://veer376.github.io/browser-sense/"
        listed = set(re.findall(r"<loc>(.*?)</loc>", (ROOT / "website/sitemap.xml").read_text(encoding="utf-8")))
        public = set()
        for page in (ROOT / "website").rglob("index.html"):
            text = page.read_text(encoding="utf-8")
            if 'name="robots" content="noindex"' in text:
                continue
            folder = page.parent.relative_to(ROOT / "website").as_posix()
            address = base + ("" if folder == "." else folder + "/")
            public.add(address)
            with self.subTest(page=folder):
                self.assertIn(f'<link rel="canonical" href="{address}">', text)
                for target in re.findall(r'(?:href|src)="(\.\.?/[^"#]*)', text):
                    self.assertTrue((page.parent / target).exists(), f"missing: {target}")
        self.assertEqual(listed, public)

    def test_the_marketplace_offers_this_plugin(self):
        def read(name):
            return json.loads((ROOT / ".claude-plugin" / name).read_text(encoding="utf-8"))
        offered = read("marketplace.json")["plugins"]
        self.assertEqual([(each["name"], each["source"]) for each in offered], [(read("plugin.json")["name"], "./")])

    def test_help_mentions_every_adapter_command(self):
        text = pw._help()
        for command in ADAPTER:
            self.assertIn(f"pw {command}", text)

    def test_diagnose_knows_every_adapter_command(self):
        self.assertLessEqual(ADAPTER - {"upstream"}, pw.diagnostics.COMMANDS)


if __name__ == "__main__":
    unittest.main()
