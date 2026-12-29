"""Live: the path a new user takes, from the README's prompt to the first conversation.

Run with `python3 scripts/e2e.py first_run`. Every test has an empty temporary home folder and its
own headless browsers. Your Chrome profile, skills and installed commands are never touched.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import support

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "skills/browser-sense/scripts/pw.py"
E2E = os.environ.get("BROWSER_SENSE_E2E") == "1"
PERSONAL = ("PLAYWRIGHT_", "PW_", "PWTEST_", "CLAUDE", "AI_AGENT", "ANTIGRAVITY_", "GEMINI_CLI", "CODEX_", "LOCAL_SYSTEM_", "SANDBOX_RUNTIME")


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@unittest.skipUnless(E2E, "Live browser test: python3 scripts/e2e.py")
class FirstRunE2E(unittest.TestCase):
    def setUp(self):
        scratch = support.Scratch("bs-first-")
        self.addCleanup(scratch.cleanup)
        sockets = support.sockets()
        self.addCleanup(sockets.cleanup)
        self.root = Path(scratch.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        cli = shlex.join(support.playwright_cli())
        self.env = {key: value for key, value in support.as_a_person(dict(os.environ)).items() if not key.startswith(PERSONAL)}
        self.env.update(
            support.home(self.home), PWTEST_SOCKETS_DIR=sockets.name, PW_OUTPUT_DIR=str(self.root / "out"), PW_PLAYWRIGHT_CLI=cli,
            CLAUDE_CODE_SESSION_ID=str(uuid4()), DISABLE_TELEMETRY="1", PYTHONDONTWRITEBYTECODE="1",
        )

    def serve(self, folder: Path) -> str:
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(folder)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def pw(self, *args: str, code: int | None = 0, command=(sys.executable, str(ADAPTER)), **env: str) -> str:
        result = subprocess.run(
            [*command, *args], env={**self.env, **env}, cwd=self.root, encoding="utf-8",
            capture_output=True, timeout=150, check=False,
        )
        if code is not None:
            self.assertEqual(result.returncode, code, f"pw {' '.join(args)}\n{result.stdout}\n{result.stderr}")
        return result.stdout + result.stderr

    def open(self, *args: str, **env: str) -> None:
        self.addCleanup(self.pw, *[arg for arg in args if arg.startswith("--session")], "close", code=None, **env)
        self.pw(*args, **env)

    def test_the_readme_prompt_installs_a_skill_that_sets_itself_up(self):
        prompt = re.search(r"^npx .*skills add .*$", (ROOT / "README.md").read_text(encoding="utf-8"), re.M).group()
        self.assertIn(" Veer376/browser-sense ", prompt)
        # Install only what a fresh clone would contain.
        clone = self.root / "browser-sense"
        shutil.copytree(ROOT / "skills", clone / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        command = shlex.split(prompt.replace("Veer376/browser-sense", clone.as_posix()))
        command[0] = shutil.which(command[0])
        self.env.pop("PW_PLAYWRIGHT_CLI")  # this person has nothing yet

        def install(home: Path, *extra: str, **agent: str) -> list[str]:
            """Run the installer as that agent, and return the folders it made."""
            home.mkdir(exist_ok=True)
            result = subprocess.run([*command, *extra], env={**self.env, **support.home(home), **agent}, cwd=self.root,
                                    encoding="utf-8", capture_output=True, timeout=150)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return sorted(path.name for path in home.iterdir() if path.is_dir() and path.name not in ("AppData", ".npm"))

        # Each agent installs it for itself, where it looks for skills, and for no other agent.
        self.assertEqual(install(self.root / "codex", CODEX_THREAD_ID="one"), [".agents"])
        self.assertEqual(install(self.root / "antigravity", ANTIGRAVITY_AGENT="1"), [".agents", ".gemini"])
        self.assertTrue((self.root / "antigravity/.gemini/config/skills/browser-sense/SKILL.md").is_file())
        self.assertEqual(install(self.home, CLAUDECODE="1"), [".agents", ".claude"])
        skill = self.home / ".agents/skills/browser-sense"
        for path in ("SKILL.md", "references/setup.md", "scripts/pw.py", "assets/icon.svg"):
            self.assertTrue((skill / path).is_file(), path)
        self.assertEqual((self.home / ".claude/skills/browser-sense").resolve(), skill.resolve())
        # Later, for another one: the line at the end of references/setup.md.
        more = re.search(r"skills add \S+ -g -y (-a claude-code .*)$", (ROOT / "skills/browser-sense/references/setup.md")
                         .read_text(encoding="utf-8"), re.M).group(1).split()
        self.assertIn("antigravity", more)
        self.assertEqual(install(self.root / "codex", *more, CODEX_THREAD_ID="one"), [".agents", ".claude", ".gemini"])

        installed = (sys.executable, str(skill / "scripts/pw.py"))
        report = json.loads(self.pw("setup", "--json", command=installed))
        self.assertEqual((report["status"], report["browser"]), ("ready", "standalone"))
        self.assertEqual({step["status"] for step in report["steps"]}, {"ok"}, report["steps"])
        self.assertEqual([step["name"] for step in report["steps"]][-3:], ["Hands", "Ears", "Eyes"])

        command = report["command"].replace("~", str(self.home)) + (".exe" if support.WINDOWS else "")
        again = json.loads(self.pw("setup", "--json", command=(command,)))
        details = {step["name"]: step["detail"] for step in again["steps"]}
        self.assertEqual(again["status"], "ready")
        self.assertIn("already there", details["Command"])

    def test_a_chrome_that_ends_at_once_is_explained(self):
        """Like in the sandbox of an agent. Python does not know Chrome's options, so it ends at once too."""
        broken = {"PLAYWRIGHT_MCP_EXECUTABLE_PATH": sys.executable}
        report = json.loads(self.pw("setup", "--json", code=1, **broken).split("\nDiagnostic:")[0])
        self.assertEqual((report["status"], report["steps"][-1]["name"]), ("failed", "Browser"))
        self.assertIn("Chrome said: ", report["steps"][-1]["detail"])
        self.assertIn("outside the sandbox", report["steps"][-1]["detail"])
        self.assertIn("Not ready.", self.pw("doctor", code=1, **broken))
        self.assertIn("open: browser_did_not_start", self.pw("diagnose", "--failures", **broken))
        self.assertIn("outside the sandbox", self.pw("open", "about:blank", code=1, **broken))

    def test_the_hello_page_conversation(self):
        page = self.serve(ROOT / "website") + "/hello/"
        self.open("open", page)
        visible = "() => ['waiting', 'ready', 'it'].map(id => !document.getElementById(id).hidden).join()"
        self.assertIn("false,true,true", self.pw("--raw", "eval", visible))
        # Version 1.0.1 and older run these commands during the setup.
        self.pw("listen", "start", "#thread", "--name", "hello", "--on", "added", "--key", "data-id", "--new-at", "end")
        person = ("() => { document.getElementById('human').value = 'are you there?';"
                  " document.getElementById('you').requestSubmit(); }")
        self.pw("eval", person)
        event = json.loads(self.pw("listen", "next", "hello", "--timeout", "20s"))
        self.assertEqual(event["text"], "are you there?")
        self.pw("replace", "#agent", "Yes, I heard you.", "--submit")
        lines = "() => [...document.querySelectorAll('#thread li')].map(li => li.className + ': ' + li.textContent).join(' | ')"
        self.assertIn("you: are you there? | agent: Yes, I heard you.", self.pw("--raw", "eval", lines))
        self.assertIn('"timeout"', self.pw("listen", "next", "hello", "--timeout", "3s", code=124))
        self.pw("eval", person)
        self.assertEqual(json.loads(self.pw("listen", "next", "hello", "--timeout", "20s"))["key"], "you-3")

    def test_the_website_shows_what_has_the_focus(self):
        site = self.serve(ROOT / "website")
        self.open("open", "about:blank")
        script = self.root / "focus.js"
        script.write_text("""async page => {
          const faint = [];
          await page.route(url => url.hostname !== '127.0.0.1', route => route.abort());
          for (const path of ['/', '/hello/', '/setup/', '/setup/#chrome', '/demo/', '/harbor/', '/guides/manual-login-and-resume/', '/guides/playwright-extension-claude-code/', '/guides/', '/guides/fill-in-web-forms/'])
            for (const colorScheme of ['light', 'dark'])
              for (const state of ['night', 'day']) {
                await page.goto('about:blank');
                await page.emulateMedia({ colorScheme, reducedMotion: 'no-preference' });
                await page.goto('SITE' + path);
                await page.keyboard.press('Tab');  // from here on the browser shows rings
                const found = await page.evaluate(state => {
                  const sky = document.getElementById('sky');
                  if (sky) sky.dataset.state = state;
                  const light = color => {
                    const [r, g, b] = color.match(/[\\d.]+/g).map(part => part / 255)
                      .map(part => part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4);
                    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
                  };
                  const behind = element => {
                    if (element === sky && state === 'day') return getComputedStyle(sky, '::before').backgroundColor;
                    const color = getComputedStyle(element).backgroundColor;
                    if (!color.startsWith('rgba')) return color;
                    return element.parentElement ? behind(element.parentElement) : 'rgb(255, 255, 255)';
                  };
                  const seen = [...document.querySelectorAll('a, button, input, pre[tabindex]')]
                    .filter(element => !element.disabled && element.checkVisibility());
                  const faint = [];
                  for (const element of seen) {
                    element.focus();
                    const { outlineStyle, outlineColor, boxShadow } = getComputedStyle(element);
                    const around = boxShadow === 'none' ? behind(element.parentElement) : boxShadow.split(')')[0] + ')';
                    const [low, high] = [light(outlineColor), light(around)].sort((a, b) => a - b);
                    const contrast = outlineStyle === 'none' ? 0 : (high + 0.05) / (low + 0.05);
                    if (contrast < 3) faint.push(`${element.id || element.textContent.trim()}: ${contrast.toFixed(2)} on ${around}`);
                  }
                  return [seen.length, faint];
                }, state);
                if (!found[0]) faint.push(`${path} has nothing to focus`);
                faint.push(...found[1].map(line => `${path} ${colorScheme} ${state} ${line}`));
              }
          return faint.length ? faint.join('; ') : 'every ring shows';
        }""".replace("SITE", site), encoding="utf-8")
        self.assertIn("every ring shows", self.pw("--raw", "run-code", f"--filename={script}"))

    def test_two_conversations_cannot_touch_each_other(self):
        page = self.serve(ROOT / "tests/fixtures") + "/listen-chat.html"
        one, two = {"CLAUDE_CODE_SESSION_ID": "one"}, {"CLAUDE_CODE_SESSION_ID": "two"}
        self.open("open", page, **one)
        self.open("open", page, **two)
        self.pw("eval", "() => localStorage.setItem('owner', 'conversation one')", **one)
        read = ("--raw", "eval", "() => String(localStorage.getItem('owner'))")
        self.assertIn("conversation one", self.pw(*read, **one))
        self.assertIn("null", self.pw(*read, **two))
        name = json.loads(self.pw("doctor", "--json", **one))["session"]
        self.assertIn("belongs to another conversation", self.pw(f"--session={name}", "snapshot", code=2, **two))

    def test_a_browser_with_its_own_folder_stays_signed_in(self):
        page = self.serve(ROOT / "tests/fixtures") + "/listen-chat.html"
        profile = ("--profile", str(self.home / ".local/share/browser-sense/profile"))
        one, two = {"CLAUDE_CODE_SESSION_ID": "one"}, {"CLAUDE_CODE_SESSION_ID": "two"}
        self.open("open", *profile, page, **one)
        self.pw("eval", "() => { document.cookie = 'signedin=yes; max-age=9999' }", **one)
        self.assertIn("already open", self.pw("open", *profile, page, code=2, **two))
        self.pw("close", **one)
        self.open("open", *profile, page, **two)
        self.assertIn("signedin=yes", self.pw("--raw", "eval", "() => document.cookie", **two))

    def test_a_page_that_is_slow_to_answer_is_not_clicked_twice(self):
        shop = self.root / "shop"
        shop.mkdir()
        (shop / "index.html").write_text("""<!doctype html><title>Shop</title>
<button id="pay">Pay</button> <output id="orders">0</output>
<script>
  pay.onclick = () => {
    orders.value = Number(orders.value) + 1;
    const end = performance.now() + 8000;  // longer than Playwright waits for an answer
    while (performance.now() < end);
  };
</script>""", encoding="utf-8")
        self.open("open", self.serve(shop) + "/")
        self.pw("click", "#pay", code=None)
        self.assertEqual(self.pw("--raw", "eval", "() => orders.value").strip(), '"1"')

    def test_a_reload_does_not_order_a_second_time(self):
        asked = []

        class Shop(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/order":
                    asked.append(self.command)
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<!doctype html><title>Shop</title><form method=post action=/order><button id=buy>Buy</button></form>")

            do_POST = do_GET

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.open("open", f"http://127.0.0.1:{server.server_port}/")
        self.pw("click", "#buy")
        self.pw("reload")
        self.assertEqual(asked, ["POST", "GET"])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "reads pixels with Pillow")
    def test_observe_sees_what_its_own_click_caused(self):
        from PIL import Image

        self.open("open", self.serve(ROOT / "website") + "/demo/")
        self.pw("click", "[aria-label='Seat C5']")
        report = json.loads(self.pw("observe", "--click", "#go", "--duration", "2s", "--fps", "4", "--json"))
        frames = json.loads(Path(report["manifest"]).read_text(encoding="utf-8"))["frames"]
        yellow = []
        for frame in frames:
            with Image.open(frame["filename"]) as image:
                top = image.convert("RGB").crop((0, 0, image.width, image.height // 8))
                yellow.append(sum(red > 240 and blue < 140 for red, _, blue in top.getdata()) > 500)
        self.assertFalse(yellow[0], "the first frame shows the page before the click")
        self.assertIn(True, yellow, "the message the click caused was missed")
        self.assertFalse(yellow[-1], "the message is gone again")
        self.assertIn("nothing to click", self.pw("observe", "--click", "#nope", "--duration", "1s", code=1))

    def test_observe_scrolls_back_to_the_target_after_a_distant_click(self):
        self.pw("setup", "--json")  # pictures need Pillow
        (self.root / "low.html").write_text(
            '<div style="height:200vh"></div>'
            '<div id="low" style="width:120px;height:80px;background:blue"></div>'
            '<div style="height:200vh"></div>'
            '<button id="far" onclick="document.querySelector(\'#low\').style.width=\'160px\'">Resize</button>',
            encoding="utf-8",
        )
        self.open("open", self.serve(self.root) + "/low.html")
        report = json.loads(self.pw("observe", "#low", "--click", "#far", "--duration", "3s", "--json"))
        manifest = json.loads(Path(report["manifest"]).read_text(encoding="utf-8"))
        frames = manifest["frames"]
        self.assertEqual(frames[0]["bounds"]["width"], 120)
        self.assertEqual(frames[-1]["bounds"]["width"], 160)
        for frame in frames:
            bounds = frame["bounds"]
            self.assertGreaterEqual(bounds["y"], 0)
            self.assertLessEqual(bounds["y"] + bounds["height"], manifest["viewport"]["height"])

    def test_observe_scrolls_to_a_target_that_never_stands_still(self):
        self.pw("setup", "--json")
        (self.root / "moving.html").write_text(
            "<style>html { scroll-behavior: smooth } @keyframes move { to { transform: translateX(200px) } }"
            "#ball { width: 80px; height: 80px; background: blue; animation: move 1s infinite alternate }</style>"
            '<div style="height:300vh"></div><div id="ball"></div><div style="height:300vh"></div>',
            encoding="utf-8",
        )
        self.open("open", self.serve(self.root) + "/moving.html")
        report = json.loads(self.pw("observe", "#ball", "--duration", "2s", "--fps", "2", "--json"))
        manifest = json.loads(Path(report["manifest"]).read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(manifest["frames"]), 2)
        for frame in manifest["frames"]:
            self.assertGreaterEqual(frame["bounds"]["y"], 0)
            self.assertLess(frame["bounds"]["y"], manifest["viewport"]["height"])

    def test_observe_explains_when_the_target_is_hidden(self):
        self.pw("setup", "--json")
        (self.root / "hidden.html").write_text(
            '<div id="hidden" style="visibility:hidden">Hidden</div>', encoding="utf-8",
        )
        self.open("open", self.serve(self.root) + "/hidden.html")
        error = self.pw("observe", "#hidden", "--duration", "1s", code=1)
        self.assertIn("target is not visible", error)

    def test_observe_keeps_time_when_a_click_navigates(self):
        (self.root / "start.html").write_text('<a id="link" href="end.html">Next</a>', encoding="utf-8")
        (self.root / "end.html").write_text("Arrived", encoding="utf-8")
        url = self.serve(self.root)
        self.pw("setup", "--json")  # pictures need Pillow
        self.open("open", url + "/start.html")
        time.sleep(10)  # The old page's clock will be well ahead of the new one's.
        start = time.monotonic()
        report = json.loads(self.pw("observe", "--click", "#link", "--duration", "3s", "--json"))
        elapsed = time.monotonic() - start
        manifest = json.loads(Path(report["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["url"], url + "/end.html")
        self.assertLess(elapsed, 12, "the observation waited for the new page's clock to catch up")
        self.assertGreaterEqual(len(manifest["frames"]), 2)
        previous = 0
        for frame in manifest["frames"]:
            self.assertGreaterEqual(frame["startedMs"], previous)
            self.assertGreaterEqual(frame["endedMs"], frame["startedMs"])
            previous = frame["endedMs"]

    def test_video_and_a_phone_sized_screen(self):
        page = self.serve(ROOT / "website") + "/demo/"
        self.pw("setup", "--json")
        self.open("open", page, "--mobile")
        self.assertLess(int(self.pw("--raw", "eval", "() => innerWidth").strip()), 500)
        self.assertIn("Close names: iPhone 15.", self.pw("open", page, "--device", "iphone 15", code=2))
        self.assertLess(int(self.pw("--raw", "eval", "() => innerWidth").strip()), 500)
        video = self.root / "clip.webm"
        self.pw("video", "start", str(video))
        self.pw("click", "[aria-label='Seat C5']")
        self.assertIn(f"Video: {video}", self.pw("video", "stop"))
        self.assertGreater(video.stat().st_size, 1000)
        self.assertIn("new browser window", self.pw("open", page))
        self.assertGreater(int(self.pw("--raw", "eval", "() => innerWidth").strip()), 900)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "makes a contact sheet with Pillow")
    def test_the_words_of_a_message_that_comes_and_goes(self):
        # The recipe in references/seeing.md.
        self.open("open", self.serve(ROOT / "website") + "/demo/")
        self.pw("click", "[aria-label='Seat C5']")
        self.pw("replace", "#name", "Maya")
        self.pw("listen", "start", "body", "--name", "after", "--on", "added,text", "--debounce", "0")
        self.pw("observe", "--click", "#go", "--duration", "2s", "--fps", "4")
        event = json.loads(self.pw("listen", "next", "after", "--include-self", "--timeout", "3s"))
        self.assertIn("Held for Maya", [item["text"] for item in event.get("items", [event])])


if __name__ == "__main__":
    unittest.main()
