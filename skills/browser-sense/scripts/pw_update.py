"""Says once a day when there is a newer release of this skill.

An installed skill is a copy, and nothing tells its owner about a better one. So `pw open` asks GitHub
for the newest release, and the agent asks the person. Nothing is installed without their yes.

Only a version number is taken from the internet. Any other words could tell an agent what to do.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pw_setup as setup
import pw_system as system

VERSION = "1.0.17"  # the same as in .claude-plugin/plugin.json
REPOSITORY = "Veer376/browser-sense"
NEWEST = f"https://github.com/{REPOSITORY}/releases/latest"  # sends you on to the page of that release
DAY = 24 * 60 * 60
# How long an answer may take. That includes the start of Node.js, which alone can take seconds on a busy computer.
WHILE_OPENING_SECONDS = 2  # nobody asked, so nobody should wait
ON_REQUEST_SECONDS = 30
INSTALL_SECONDS = 300
# Node.js, because Python on a Mac often comes without the certificates that https needs.
LOOK = ("fetch(process.argv[1], { method: 'HEAD', redirect: 'manual' })"
        ".then(answer => console.log(answer.headers.get('location')))")


def _number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _memory() -> Path:
    return Path.home() / ".local/state/pw-adapter/update.json"


def _remembered() -> dict[str, object]:
    try:
        found = json.loads(_memory().read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError):  # RuntimeError: this computer does not say where the home folder is
        return {}
    return found if isinstance(found, dict) else {}


def _remember(**news: object) -> None:
    _memory().parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    system.write_private(_memory(), json.dumps({**_remembered(), **news}))


def _is_the_source() -> bool:
    """Somebody works on browser-sense itself here."""
    folder = setup.ADAPTER.parents[3]
    return (folder / ".git").exists() and (folder / ".claude-plugin/plugin.json").exists()


class Question:
    """What is the newest release? Asked while the browser starts, so that nobody waits for the answer."""

    def __init__(self, env: dict[str, str]):
        self.process = None
        node = shutil.which("node", path=env.get("PATH"))
        if node:
            with contextlib.suppress(OSError):
                self.process = subprocess.Popen([node, "-e", LOOK, NEWEST], env=env, stdin=subprocess.DEVNULL,
                                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **system.TEXT)

    def answer(self, seconds: float) -> str | None:
        if not self.process:
            return None
        try:
            said, _ = self.process.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate()
            return None
        page = rf"https://github\.com/{REPOSITORY}/releases/tag/v(\d{{1,4}}\.\d{{1,4}}\.\d{{1,4}})"
        found = re.fullmatch(page, said.strip(), re.ASCII)
        return found[1] if found else None


def daily(env: dict[str, str]) -> Question | None:
    """The question, unless it was asked in the last 24 hours or nobody is there to hear the answer."""
    known = _remembered()
    asked = known.get("asked")
    if isinstance(asked, (int, float)) and 0 <= time.time() - asked < DAY:
        return None
    if known.get("off") or env.get("CI") or _is_the_source():
        return None
    try:
        _remember(asked=int(time.time()))  # before the answer, so that two agents do not both ask the person
    except (OSError, RuntimeError):
        return None
    return Question(env)


def tell(question: Question) -> None:
    newest = question.answer(WHILE_OPENING_SECONDS)
    if not newest or _number(newest) <= _number(VERSION) or newest == _remembered().get("skip"):
        return
    with contextlib.suppress(OSError):
        _remember(newest=newest)
    command = setup.linked_command() or setup.without_command()
    print(f"browser-sense {newest} is out, and this is {VERSION}. First finish what you are doing. "
          "Then ask the person if you may update it, and run what they choose:\n"
          f"  yes                  {command} update\n"
          f"  not this one         {command} update --skip\n"
          f"  never ask me again   {command} update --off", file=sys.stderr)


# --------------------------------------------------------------------------
# `pw update`


def _installers() -> list[list[str]] | None:
    """What installs a newer version over this copy, or None if somebody put it here in another way."""
    plugin = setup.plugin_folder(setup.ADAPTER)
    if plugin:
        shop, name = plugin.parts[-2:]
        return [["claude", "plugin", "marketplace", "update", shop], ["claude", "plugin", "update", f"{name}@{shop}"]]
    if setup.ADAPTER.parents[1] == (Path.home() / ".agents/skills/browser-sense").resolve():
        return [["npx", "-y", "skills", "update", "browser-sense", "-g", "-y"]]
    return None


def _installed() -> tuple[str, Path]:
    """The newest version that is on this computer now, and its pw.py. Claude Code keeps each one in its own folder."""
    plugin = setup.plugin_folder(setup.ADAPTER)
    copies = [setup.ADAPTER, *(plugin.glob("*/skills/browser-sense/scripts/pw.py") if plugin else ())]
    found = []
    for copy in copies:
        with contextlib.suppress(OSError):
            text = copy.with_name("pw_update.py").read_text(encoding="utf-8")
            version = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"', text, re.M)
            if version:
                found.append((_number(version[1]), version[1], copy))
    return max(found)[1:] if found else (VERSION, setup.ADAPTER)


def _install(commands: list[list[str]]) -> str | None:
    """Run them, and return what went wrong."""
    for command in commands:
        program = shutil.which(command[0])
        if not program:
            return f"`{command[0]}` was not found."
        try:
            result = subprocess.run([program, *command[1:]], **system.TEXT, stdin=subprocess.DEVNULL,
                                    capture_output=True, check=False, timeout=INSTALL_SECONDS)
        except subprocess.TimeoutExpired:
            return f"`{' '.join(command)}` did not finish within {INSTALL_SECONDS // 60} minutes."
        if result.returncode:
            return setup.with_advice(f"`{' '.join(command)}` failed. {setup.why(result.stderr or result.stdout)}")
    return None


def _needs_setup(adapter: Path) -> bool:
    """A new version can need a newer Playwright CLI, and a plugin moves to another folder."""
    check = subprocess.run([sys.executable, str(adapter), "doctor", "--json"], **system.TEXT,
                           capture_output=True, check=False)
    try:
        return not json.loads(check.stdout)["setupDone"]
    except (ValueError, KeyError, TypeError):
        return True


def update(raw_args: list[str], env: dict[str, str]) -> int:
    parser = argparse.ArgumentParser(
        prog="pw update", description="Install the newest release of browser-sense, after the person said yes.")
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--skip", action="store_true", help="do not mention this release again, only the next one")
    choice.add_argument("--off", action="store_true", help="stop looking for new releases")
    choice.add_argument("--on", action="store_true", help="look for them again, once a day")
    options = parser.parse_args(raw_args)
    if options.off or options.on:
        _remember(off=options.off)
        print("browser-sense no longer looks for new releases. `pw update` still installs them." if options.off
              else "browser-sense looks for a new release once a day.")
        return 0

    newest = _remembered().get("newest") if options.skip else None
    newest = newest if isinstance(newest, str) else Question(env).answer(ON_REQUEST_SECONDS)
    if not newest:
        print("GitHub did not say which release is the newest. Try again later.", file=sys.stderr)
        return 1
    if _number(newest) <= _number(VERSION):
        print(f"browser-sense {VERSION} is the newest release.")
        return 0
    if options.skip:
        _remember(skip=newest)
        print(f"You will not hear about {newest} again, only about the release after it.")
        return 0

    if _is_the_source():
        print(f"This is the source of browser-sense, so update it with git: {setup.ADAPTER.parents[3]}", file=sys.stderr)
        return 1
    commands = _installers()
    if not commands:
        print(f"This copy was not installed for the whole computer: {setup.ADAPTER.parents[1]}\n"
              "Update it the way it was installed. For the skills installer, in the folder of the project:\n"
              "  npx -y skills update browser-sense -p -y", file=sys.stderr)
        return 1
    print(f"Updating browser-sense from {VERSION} to {newest}...", flush=True)
    problem = _install(commands)
    # Python knows a changed file only by its size and its time, so it could go on with what it compiled before.
    shutil.rmtree(setup.ADAPTER.with_name("__pycache__"), ignore_errors=True)
    version, adapter = _installed()
    if _number(version) <= _number(VERSION):
        print(f"Still {VERSION}. {problem or 'The place it was installed from does not have the new release yet.'}\n"
              f"This installs it again from the start: npx -y skills add {REPOSITORY} -g -y", file=sys.stderr)
        return 1
    print(f"Done: browser-sense {version}. Read {adapter.parents[1] / 'SKILL.md'} again, because it may have changed.")
    if _needs_setup(adapter):
        print(f"Then run this once: {setup.without_command(adapter)} setup")
    if setup.plugin_folder(adapter):
        print("The person restarts Claude Code when it suits them. Until then it shows you the old instructions.")
    return 0
