"""`pw setup`, `pw pair` and `pw unpair`: from nothing installed to a working browser.

Everything lands in the user's own folders and nothing needs admin rights:

  ~/.local/share/browser-sense/playwright-cli-...  Microsoft's Playwright CLI
  ~/.local/share/browser-sense/python              a private Python with Pillow, for contact sheets
  ~/.local/bin/pw                                  the command itself
  Playwright's own cache folder                    its video encoder, about 1 MB

Setup is safe to repeat: it keeps what works and adds what is missing.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import http.server
import importlib.util
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable

import pw_diagnostics as diagnostics
import pw_listen as listen
import pw_system as system

ADAPTER = Path(__file__).resolve().with_name("pw.py")
HELLO_URL = "https://veer376.github.io/browser-sense/setup/"
CONNECT_URL = f"{HELLO_URL}#chrome"  # the same page, before an agent can control it
EXTENSION = "mmlmfjhmonkocbjadbfplnigmagldckm"
PLAYWRIGHT_CLI = "0.1.19"  # the version that all of this is tested with
MINIMUM_NODE = 20
TOKEN_LINE = re.compile(r"(?:export )?(?:PLAYWRIGHT_MCP_EXTENSION_TOKEN=)?([\"']?)([A-Za-z0-9_-]{43})\1")
PILLOW = "Pillow>=10,<13"
DOWNLOAD_SECONDS = 300
CHECK_SECONDS = 60
PAIR_SECONDS = 600
READING_SECONDS = 8  # how long the page with the steps stays in front when nothing has to be installed
CHECK_SESSION = "setup-check"
# The self-test must not claim its session for one conversation: the next one repeats it.
IDENTITY = (
    "ANTIGRAVITY_CONVERSATION_ID",
    "CLAUDE_CODE_SESSION_ID",
    "CODEX_SESSION_ID",
    "CODEX_THREAD_ID",
    "LOCAL_SYSTEM_CONVERSATION_ID",
    "PLAYWRIGHT_CLI_SESSION",
)
CHECK_PAGE = """<!doctype html><title>browser-sense check</title>
<h1>browser-sense check</h1>
<button onclick="this.textContent = 'clicked'; setTimeout(say, 2500)">press me</button>
<ul id="log"></ul>
<script>
  function say() {
    const line = document.createElement('li');
    line.textContent = 'something happened';
    document.getElementById('log').append(line);
  }
</script>
"""


class SetupProblem(RuntimeError):
    """Something only the person, or a command outside a sandbox, can fix."""


def sandbox_problem(env: dict[str, str]) -> str | None:
    """Agents can run commands in a sandbox where Chrome cannot start; say so at once."""
    if env.get("CODEX_SANDBOX") or env.get("CODEX_SANDBOX_NETWORK_DISABLED"):
        agent, how = "Codex", "request escalated permissions for it"
    elif env.get("ANTIGRAVITY_CONVERSATION_ID") and system.in_mac_sandbox():
        agent, how = "Antigravity", "set BypassSandbox to true for it"
    elif env.get("SANDBOX_RUNTIME"):
        agent, how = "Claude Code", "turn the sandbox off for this one command"
    else:
        return None
    return (
        f"{agent} ran this command inside its sandbox, which blocks Chrome and often the network and ~/.local. "
        f"Run the same command again outside the sandbox ({how})."
    )


def blocked_folder(problem: OSError) -> str | None:
    """A sandbox that does not say it is there still shows: pw has no access to its own folders."""
    folders = (own_folder(), _failed_test().parent, Path.home() / ".local/bin")
    path = Path(problem.filename) if isinstance(problem.filename, str) else None
    if problem.errno not in (errno.EPERM, errno.EACCES, errno.EROFS) or path is None:
        return None
    if not any(path == folder or folder in path.parents or path in folder.parents for folder in folders):
        return None
    return f"pw has no access to {path}. {diagnostics.LEAVE_THE_SANDBOX}"


def check_folder() -> None:
    """Every command writes here first. Better to stop now than to have each part of setup fail in its own way."""
    folder = _failed_test().parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    (folder / "global.lock").open("a").close()


def own_folder() -> Path:
    return Path.home() / ".local/share/browser-sense"


# --------------------------------------------------------------------------
# Playwright CLI, in the version that works with this skill


def cli_program() -> Path:
    return own_folder() / f"playwright-cli-{PLAYWRIGHT_CLI}" / "node_modules/@playwright/cli/playwright-cli.js"


def install_cli(env: dict[str, str]) -> None:
    npm = shutil.which("npm", path=env.get("PATH"))
    if not npm:
        raise SetupProblem(f"npm is missing. {node_advice()}")
    own_folder().mkdir(parents=True, exist_ok=True)
    # Next to its final place, so that a download that stops halfway never looks finished.
    folder = Path(tempfile.mkdtemp(prefix=".download-", dir=own_folder()))
    try:
        result = subprocess.run(
            [npm, "install", "--prefix=.", "--no-audit", "--no-fund", "--ignore-scripts", "--loglevel=error",
             "--cache=.cache", f"@playwright/cli@{PLAYWRIGHT_CLI}"],
            cwd=folder, env=env, **system.TEXT, capture_output=True, check=False, timeout=DOWNLOAD_SECONDS,
        )
        if result.returncode:
            lines = [line for line in result.stderr.splitlines() if line.strip()] or ["unknown error"]
            raise SetupProblem(f"Playwright CLI could not be downloaded: {lines[0]}")
        shutil.rmtree(folder / ".cache", ignore_errors=True)
        final = cli_program().parents[3]
        shutil.rmtree(final, ignore_errors=True)
        system.replace(folder, final)
    except subprocess.TimeoutExpired as exc:
        raise SetupProblem("downloading Playwright CLI took too long; check the network and try again") from exc
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# --------------------------------------------------------------------------
# Pillow, in a private Python


def private_python() -> Path:
    return own_folder() / ("python/Scripts/python.exe" if system.WINDOWS else "python/bin/python3")


def has_pillow(python: Path | None = None) -> bool:
    if python is None:
        return importlib.util.find_spec("PIL") is not None
    if not python.is_file():
        return False
    result = subprocess.run([str(python), "-c", "import PIL.Image"], capture_output=True, check=False)
    return result.returncode == 0


def use_private_python(argv: list[str]) -> None:
    """Restart `pw observe` under the private Python when only that one has Pillow."""
    python = private_python()
    if os.environ.get("PW_PRIVATE_PYTHON") or has_pillow() or not python.is_file():
        return
    command, env = [str(python), str(ADAPTER), *argv], dict(os.environ, PW_PRIVATE_PYTHON="1")
    if system.WINDOWS:  # where execve returns to the shell before the work is done
        raise SystemExit(subprocess.run(command, env=env, check=False).returncode)
    os.execve(command[0], command, env)


def ensure_pillow() -> str:
    if has_pillow():
        return "already there"
    python = private_python()
    if has_pillow(python):
        return "already there"
    if importlib.util.find_spec("ensurepip") is None:
        raise SetupProblem("this Python cannot make a private folder for Pillow. "
                           "On Debian and Ubuntu, `sudo apt install python3-venv` adds that")
    folder = python.parent.parent
    folder.parent.mkdir(parents=True, exist_ok=True)
    commands = [
        [sys.executable, "-m", "venv", "--clear", str(folder)],
        [str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
         "--only-binary=:all:", PILLOW],
    ]
    for command in commands:
        try:
            result = subprocess.run(
                command, **system.TEXT, capture_output=True, check=False, timeout=DOWNLOAD_SECONDS
            )
        except subprocess.TimeoutExpired as exc:
            raise SetupProblem("installing Pillow took too long") from exc
        if result.returncode:
            detail = (result.stderr.strip() or result.stdout.strip() or "unknown error").splitlines()
            raise SetupProblem(f"could not install Pillow: {detail[-1]}")
    return "installed in a private folder"


# --------------------------------------------------------------------------
# The `pw` command


def _starts(path: Path) -> Path | None:
    """The copy of this skill that a command starts, or None if it is somebody else's."""
    try:
        if not system.WINDOWS:
            target = Path(os.path.realpath(path))
            return target if target.as_posix().endswith("/browser-sense/scripts/pw.py") else None
        with zipfile.ZipFile(path.with_suffix(".exe")) as program:
            lines = program.read("__main__.py").decode().splitlines()
        return Path(lines[1][2:]) if lines[0] == WINDOWS_MARK else None
    except (OSError, KeyError, IndexError, ValueError, zipfile.BadZipFile):
        return None


def is_ours(path: Path) -> bool:
    return _starts(path) == ADAPTER


def _is_outdated(path: Path) -> bool:
    """On Windows the command also names the Python that runs it, and that one may be gone by now."""
    return system.WINDOWS and f'#!"{sys.executable}"'.encode() not in path.with_suffix(".exe").read_bytes()


def _is_stale(path: Path) -> bool:
    """Left behind by an earlier copy of this skill that has since moved, or by an older version of this plugin."""
    start = _starts(path)
    if start is None:
        return False
    return not start.exists() or (_plugin(start) is not None and _plugin(start) == _plugin(ADAPTER))


def _plugin(adapter: Path) -> Path | None:
    """Claude Code keeps each version of a plugin in a folder of its own: plugins/cache/<shop>/<plugin>/<version>/."""
    folder = adapter.parents[4] if len(adapter.parents) > 6 else None
    return folder if folder and folder.parts[-4:-2] == ("plugins", "cache") else None


WINDOWS_MARK = "# browser-sense"


def windows_program(code: str) -> bytes:
    """A `.exe` that runs Python code: the small starter that pip puts in front of every Python command.

    A `pw.cmd` would be less work, but then an address with `&` in it starts a second program.
    """
    import ensurepip

    wheel = next((Path(ensurepip.__file__).parent / "_bundled").glob("pip-*.whl"))
    starter = {"ARM64": "t64-arm.exe", "x86": "t32.exe"}.get(platform.machine(), "t64.exe")
    with zipfile.ZipFile(wheel) as pip:
        program = pip.read(f"pip/_vendor/distlib/{starter}")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as files:
        files.writestr("__main__.py", code)
    return program + f'#!"{sys.executable}"\n'.encode() + archive.getvalue()


def _install_command(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if system.WINDOWS:
        target.with_suffix(".exe").write_bytes(windows_program(
            f"{WINDOWS_MARK}\n# {ADAPTER}\nimport runpy\nrunpy.run_path({str(ADAPTER)!r}, run_name='__main__')\n"))
        return
    if not os.access(ADAPTER, os.X_OK):
        ADAPTER.chmod(ADAPTER.stat().st_mode | 0o755)
    target.unlink(missing_ok=True)
    target.symlink_to(ADAPTER)


def ensure_command() -> tuple[str, str]:
    """Return (command to type, what happened). Never replaces somebody else's command."""
    folder = Path.home() / ".local/bin"
    for name in ("pw", "browser-sense"):
        target = folder / name
        found = shutil.which(name)
        ours = is_ours(target)
        if ours and not _is_outdated(target):
            return _typed(name, target), "already there"
        taken = any(path.exists() or path.is_symlink() for path in (target, target.with_suffix(".exe")))
        if not ours and not _is_stale(target) and (taken or found and not is_ours(Path(found))):
            continue
        try:
            _install_command(target)
        except (OSError, KeyError, StopIteration, ImportError):
            return _without_command(), "`pw` could not be installed, but this works all the same"
        return _typed(name, target), "installed"
    return _without_command(), "not installed: `pw` already belongs to another program"


def _without_command() -> str:
    return f'python "{ADAPTER.as_posix()}"' if system.WINDOWS else f"python3 {ADAPTER}"


def linked_command() -> str | None:
    """What to type for this skill. ~/.local/bin is often not on PATH, and the full path works all the same."""
    folder = Path.home() / ".local/bin"
    return next((_typed(name, folder / name) for name in ("pw", "browser-sense") if is_ours(folder / name)), None)


def _typed(name: str, target: Path) -> str:
    found = shutil.which(name)
    if found and is_ours(Path(found)):
        return name
    # Works in Git Bash and in PowerShell, also when the name of the person's folder has a space.
    return f"~/.local/bin/{name}" if system.WINDOWS else str(target)


# --------------------------------------------------------------------------
# Prerequisites


def why(output: str) -> str:
    """The line that says why. A crash in Node.js starts with where it happened, not with why."""
    chrome = re.findall(r"^\[pid=\d+\]\[err\] (?:\[[^\]]*\] ?)?(.*\S)", output, re.M)
    if chrome:
        return "Chrome said: " + " / ".join(dict.fromkeys(chrome[-2:]))
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return next((line for line in lines if re.match(r"\w*Error\b.*: ", line)), lines[0] if lines else "no output")


def with_advice(problem: str) -> str:
    """Say what to do when the words of npm or Node.js mean: not allowed."""
    if re.search(r"\b(EPERM|EACCES|EROFS)\b", problem) and diagnostics.LEAVE_THE_SANDBOX not in problem:
        return f"{problem}\n    {diagnostics.LEAVE_THE_SANDBOX}"
    return problem


def node_advice() -> str:
    shortcut = (" (or `brew install node`)" if system.MAC
                else " (or `winget install OpenJS.NodeJS.LTS`)" if system.WINDOWS else "")
    return f"Install Node.js {MINIMUM_NODE} or newer from https://nodejs.org{shortcut}, then run setup again."


def check_node(env: dict[str, str]) -> str:
    node = shutil.which("node", path=env.get("PATH"))
    if not node or not shutil.which("npm", path=env.get("PATH")):
        raise SetupProblem(f"Node.js is missing. {node_advice()}")
    version = subprocess.run([node, "--version"], **system.TEXT, capture_output=True, check=False).stdout.strip()
    major = re.match(r"v(\d+)\.", version)
    if not major or int(major.group(1)) < MINIMUM_NODE:
        raise SetupProblem(f"Node.js is too old ({version or 'unknown version'}). {node_advice()}")
    return version


def check_chrome(env: dict[str, str]) -> str:
    executable = env.get("PLAYWRIGHT_MCP_EXECUTABLE_PATH")
    if not executable or not os.access(executable, os.X_OK):
        raise SetupProblem(
            "Google Chrome is missing. Install it from https://www.google.com/chrome, then run setup again."
        )
    return "found"


def fetch_cli(cli: Callable[[dict[str, str]], list[str]], env: dict[str, str]) -> str:
    try:
        command = cli(env)  # downloads it
    except RuntimeError as exc:
        raise SetupProblem(with_advice(str(exc))) from exc
    result = subprocess.run([*command, "--version"], env=env, **system.TEXT, capture_output=True, check=False)
    if result.returncode:
        raise SetupProblem(with_advice(f"Playwright CLI does not start. {why(result.stderr)}"))
    return result.stdout.strip().splitlines()[-1]


def fetch_video_encoder(command: list[str], env: dict[str, str]) -> str:
    """Playwright CLI records video only once its own small ffmpeg build is installed."""
    try:
        result = subprocess.run(
            [*command, "install-browser", "ffmpeg"], env=env, **system.TEXT, capture_output=True,
            check=False, timeout=DOWNLOAD_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise SetupProblem("downloading the video encoder took too long") from exc
    if result.returncode:
        raise SetupProblem("the video encoder could not be downloaded")
    return "ready"


# --------------------------------------------------------------------------
# Self-test: hands, eyes and ears on a page this command serves itself


@contextlib.contextmanager
def _check_page():
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - name required by http.server
            body = CHECK_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _failed_test() -> Path:
    """Only there while the last browser test failed: everything can be installed and Chrome still not start."""
    return Path.home() / ".local/state/pw-adapter/failed-browser-test.json"


def failed_test() -> str | None:
    """For `pw doctor`."""
    try:
        test = json.loads(_failed_test().read_text(encoding="utf-8"))
        return f"The browser test of `pw setup` failed on {test['at']}. {test['problem']}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


class SelfTest:
    """Drives this same adapter, in a separate headless browser that is closed afterwards."""

    def __init__(self, source_env: dict[str, str], output: str):
        self.env = {key: value for key, value in source_env.items() if key not in IDENTITY}
        self.env.update(PW_BROWSER_MODE="standalone", PW_OUTPUT_DIR=output)
        self.video = Path(output) / "check.webm"

    def pw(self, *args: str) -> str:
        started = time.monotonic()
        try:
            result = subprocess.run(
                [sys.executable, str(ADAPTER), f"--session={CHECK_SESSION}", *args],
                env=self.env, **system.TEXT, capture_output=True, check=False, timeout=CHECK_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            diagnostics.step(args[0], time.monotonic() - started, error=exc)
            raise SetupProblem(f"`pw {args[0]}` did not answer within {CHECK_SECONDS} s") from exc
        if result.returncode:
            if args[0] != "close":  # one that fails changes nothing for the person
                # The test has no identity of its own on purpose, so its own diary is one that nobody reads.
                diagnostics.step(args[0], time.monotonic() - started, result)
            output = result.stderr or result.stdout
            problem = f"`pw {args[0]}` failed. {why(output)}"
            if args[0] == "open" and diagnostics.LEAVE_THE_SANDBOX not in problem:
                problem += f"\n    {diagnostics.LEAVE_THE_SANDBOX}"
            raise SetupProblem(problem)
        return result.stdout

    def hands(self, url: str, video: bool) -> str:
        self.pw("open", url)
        if video:
            self.pw("video", "start", str(self.video))
        self.pw("listen", "start", "#log", "--name", "check", "--on", "added", "--debounce", "0")
        self.pw("click", "button")
        if self.pw("--raw", "eval", "() => document.querySelector('button').textContent").strip() != '"clicked"':
            raise SetupProblem("the click did not reach the page")
        return "opened a test page and pressed its button"

    def ears(self) -> str:
        event = json.loads(self.pw("listen", "next", "check", "--timeout", "20s", "--include-self"))
        if event.get("text") != "something happened":
            raise SetupProblem("the listener reported the wrong change")
        return "woke up when the page changed"

    def eyes(self, sheets: bool, video: bool) -> str:
        did = ["took a screenshot"]
        self.pw("screenshot")
        if sheets:
            report = json.loads(self.pw("observe", "--duration", "1s", "--every", "500ms", "--json"))
            if not report["contactSheets"] or not all(Path(sheet).is_file() for sheet in report["contactSheets"]):
                raise SetupProblem("no contact sheet was written")
            did.append("made a contact sheet")
        if video:
            self.pw("video", "stop")
            did.append("recorded a video")
        return ", ".join(did)

    def close(self) -> None:
        with contextlib.suppress(SetupProblem):
            self.pw("close")


# --------------------------------------------------------------------------
# Commands


class Report:
    def __init__(self, as_json: bool):
        self.as_json = as_json
        self.steps: list[dict[str, str]] = []

    @contextlib.contextmanager
    def patience(self, doing: str):
        """Say what is going on when a step takes a while, so that nobody thinks it hangs."""
        timer = threading.Timer(2, lambda: print(f"    {doing}...", flush=True))
        timer.daemon = True
        if not self.as_json:
            timer.start()
        try:
            yield
        finally:
            timer.cancel()

    def add(self, name: str, status: str, detail: str) -> None:
        self.steps.append({"name": name, "status": status, "detail": detail})
        if not self.as_json:
            mark = {"ok": "✓", "warning": "!", "problem": "✗"}[status]
            print(f"  {mark} {name:<15}{detail}", flush=True)

    def finish(self, status: str, **extra: str) -> None:
        if self.as_json:
            print(json.dumps({"status": status, **extra, "steps": self.steps}, indent=2))


def setup(
    raw_args: list[str],
    source_env: dict[str, str],
    environment: Callable[[dict[str, str]], dict[str, str]],
    cli: Callable[[dict[str, str]], list[str]],
) -> int:
    parser = argparse.ArgumentParser(
        prog="pw setup",
        description="Install what is missing, then test hands, eyes and ears. Safe to repeat.",
    )
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of a list")
    options = parser.parse_args(raw_args)
    report = Report(options.json)
    if not options.json:
        print("Setting up browser-sense. The first run downloads a few files.\n", flush=True)
    env = environment(source_env)
    check_folder()

    checks = [
        ("Node.js", lambda: check_node(env)),
        ("Google Chrome", lambda: check_chrome(env)),
        ("Playwright CLI", lambda: fetch_cli(cli, env)),
    ]
    blocked = False
    for name, check in checks:
        if blocked and name == "Playwright CLI":
            break
        try:
            with report.patience("downloading Playwright CLI, about 20 MB"):
                detail = check()
            report.add(name, "ok", detail)
        except SetupProblem as exc:
            report.add(name, "problem", str(exc))
            blocked = True
    if blocked:
        report.finish("needs_you")
        return 1

    works = {}
    for name, install, needs_it, doing in (
        ("Contact sheets", ensure_pillow, "pw observe", "downloading Pillow, which draws them"),
        ("Video", lambda: fetch_video_encoder(cli(env), env), "pw video", "downloading the video encoder"),
    ):
        try:
            with report.patience(doing):
                detail = install()
            report.add(name, "ok", detail)
            works[name] = True
        except SetupProblem as exc:
            works[name] = False
            report.add(name, "warning", f"{exc}. Everything except `{needs_it}` works.")
    command, detail = ensure_command()
    report.add("Command", "ok" if linked_command() else "warning", f"{command} ({detail})")

    if not options.json:
        print("\nTesting on a page of its own, in a separate browser:\n", flush=True)
    with tempfile.TemporaryDirectory(prefix="browser-sense-") as output, _check_page() as url:
        test = SelfTest(source_env, output)
        try:
            with report.patience("starting the browser"):
                detail = test.hands(url, works["Video"])
            report.add("Hands", "ok", detail)
            report.add("Ears", "ok", test.ears())
            report.add("Eyes", "ok", test.eyes(works["Contact sheets"], works["Video"]))
        except SetupProblem as exc:
            report.add("Browser", "problem", str(exc))
            with contextlib.suppress(OSError):
                now = time.strftime("%Y-%m-%d %H:%M")
                system.write_private(_failed_test(), json.dumps({"at": now, "problem": str(exc).splitlines()[0]}))
            report.finish("failed", command=command)
            return 1
        finally:
            test.close()

    _failed_test().unlink(missing_ok=True)
    mode = env["PW_BROWSER_MODE"]
    report.finish("ready", command=command, browser=mode, hello=HELLO_URL)
    if not options.json:
        print("\nReady. " + (
            "It uses your own Chrome, which is already paired."
            if mode == "existing"
            else "Until their own Chrome is connected, it uses a separate browser without any logins."
        ))
        steps = [f"Say hello:             {command} open --headed {HELLO_URL}", f"Finish:                {command} close"]
        if mode != "existing":
            steps.insert(0, f"Connect their Chrome:  {command} pair --install")
        print("\nNext, together with the person. references/setup.md says how, from step 2 on:")
        for number, step in enumerate(steps, 1):
            print(f"  {number}. {step}")
    return 0


def save_token(copied: str, token_file: Path) -> None:
    """Accept the bare token or the whole line that the extension shows, and never repeat what it was."""
    if len(copied.strip().splitlines()) > 1:
        raise SetupProblem("The copied text has more than one line; copy only the Playwright extension token.")
    found = TOKEN_LINE.fullmatch(copied.strip())
    if not found:
        raise SetupProblem("The copied text is not a valid Playwright extension token. "
                           "Copy it again from the page that the extension's icon opens.")
    token_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    token_file.parent.chmod(0o700)
    system.write_private(token_file, f"PLAYWRIGHT_MCP_EXTENSION_TOKEN={found.group(2)}\n")


def _token_is_copied(token_file: Path) -> bool:
    try:
        save_token(system.clipboard(), token_file)
    except (SetupProblem, OSError):  # on Windows another program can hold the clipboard for a moment
        return False
    return True


def _wait_for_token(token_file: Path, seen: str, seconds: float | None) -> int:
    """Look at the clipboard only when the person has just copied something."""
    deadline = time.monotonic() + (24 * 3600 if seconds is None else seconds)
    while True:
        change = system.clipboard_change(seen, max(deadline - time.monotonic(), 0))
        if change == seen:
            return listen.EXIT_TIMEOUT
        seen = change
        if _token_is_copied(token_file):
            return 0


def pair(raw_args: list[str], token_file: Path) -> int:
    parser = argparse.ArgumentParser(
        prog="pw pair",
        description="Let the agent use your own Chrome, with your logins, from now on.",
    )
    parser.add_argument(
        "--install", action="store_true",
        help="show the two steps in your Chrome, and wait until the Playwright Extension's token is copied",
    )
    parser.add_argument(
        "--timeout", type=listen.timeout, default=PAIR_SECONDS, metavar="TIME",
        help="how long --install waits (default 10m)",
    )
    parser.add_argument("--stdin", action="store_true", help="read the token from standard input, not the clipboard")
    parser.add_argument("--dia", action="store_true", help="save it for the Dia browser (references/dia.md)")
    options = parser.parse_args(raw_args)
    code = 0
    try:
        if options.dia:
            token_file = token_file.with_name("dia.env")
        if options.install:
            code = _install_and_wait(token_file, options.timeout)
        else:
            save_token(sys.stdin.read() if options.stdin else system.clipboard(), token_file)
    except (SetupProblem, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if code == 0:
        if options.dia:
            print(f"Saved in {token_file}, readable only by you.")
        else:
            print(f"Saved in {token_file}, readable only by you. From now on `pw open` uses your own Chrome.")
            print("If this session has a separate browser open, run `pw close` first.")
    return code


def _token_page() -> str | None:
    """The extension's page with the token, once the extension is in one of the person's Chrome profiles."""
    # The page has had another name before, so take the one that is really there.
    pages = [page for name in ("manage.html", "status.html")
             for page in system.chrome_data().glob(f"*/Extensions/{EXTENSION}/*/{name}")]
    if not pages:
        return None
    return f"chrome-extension://{EXTENSION}/{max(pages, key=lambda page: page.stat().st_mtime).name}"


def _show_token_page(copied: threading.Event) -> None:
    """Open the page with the token as soon as it exists, so nobody has to look for the extension's icon."""
    pause = READING_SECONDS if _token_page() else 1
    while not copied.wait(pause):
        with contextlib.suppress(OSError):  # Chrome may be moving the folder right now
            page = _token_page()
            if page:
                system.open_in_chrome(page)
                return


def _install_and_wait(token_file: Path, seconds: float | None) -> int:
    seen = system.clipboard_change("", 0)
    if _token_is_copied(token_file):  # before this command ran, or while an earlier one was stopped
        return 0
    if not system.open_in_chrome(CONNECT_URL):
        print(f"Open this page in Chrome: {CONNECT_URL}")
    print("1. Click \"Open its page\" there, then \"Add to Chrome\".")
    print("2. Copy the token on the page that opens by itself. Do not paste it anywhere.")
    print("   If no page opens, click the Playwright Extension's icon. It may be under the puzzle piece.")
    print("Waiting until it is copied...", flush=True)
    copied = threading.Event()
    threading.Thread(target=_show_token_page, args=(copied,), daemon=True).start()
    try:
        code = _wait_for_token(token_file, seen, seconds)
    finally:
        copied.set()
    if code:
        print("No token was copied in time. Run the same command again to go on waiting.")
    return code


def unpair(raw_args: list[str], token_file: Path) -> int:
    argparse.ArgumentParser(
        prog="pw unpair", description="Forget your own Chrome and go back to a separate browser."
    ).parse_args(raw_args)
    if token_file.is_file():
        token_file.unlink()
        print("Unpaired: the saved token is deleted. `pw open` uses a separate browser again.")
    else:
        print("Nothing to forget: your own Chrome is not paired.")
    return 0
