"""Everything that macOS, Windows and Linux do differently, in one place."""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
# Node.js and web pages speak UTF-8. Python on Windows would read them as something else.
TEXT = {"text": True, "encoding": "utf-8", "errors": "replace"}
POWERSHELL = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]

if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.OpenProcess.restype = wintypes.HANDLE

    class _Overlapped(ctypes.Structure):
        _fields_ = [("internal", ctypes.c_void_p), ("internal_high", ctypes.c_void_p),
                    ("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD), ("event", wintypes.HANDLE)]
else:
    import fcntl


def speak_utf8() -> None:
    """An agent reads this command's output as UTF-8, also on Windows."""
    if WINDOWS:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")


def as_typed(words: list[str], env: dict[str, str]) -> list[str]:
    """Git Bash turns a word like `/help` into `C:/Program Files/Git/help` on its way here. Turn it back.

    `/c/Users/...` and `/tmp/...` are real places, and it translates those correctly.
    """
    tool = shutil.which("cygpath", path=env.get("PATH")) if WINDOWS and env.get("MSYSTEM") else None
    if not tool:
        return words
    root = Path(tool).parents[2].as_posix()  # C:/Program Files/Git/usr/bin/cygpath.exe
    return [re.sub(rf"^(--?[\w-]+=)?{re.escape(root)}/", lambda found: (found[1] or "") + "/", word, flags=re.I)
            for word in words]


# --------------------------------------------------------------------------
# Files


@contextlib.contextmanager
def locked(path: Path, shared: bool = False):
    """Hold a lock that ends with this process, however it ends."""
    with path.open("a+") as file:
        if not WINDOWS:
            fcntl.flock(file.fileno(), fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            yield
            return
        handle, place = wintypes.HANDLE(msvcrt.get_osfhandle(file.fileno())), _Overlapped()
        if not _kernel.LockFileEx(handle, 0 if shared else 2, 0, 1, 0, ctypes.byref(place)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            _kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(place))


def replace(source: Path, target: Path) -> None:
    """Put a finished file in place. Windows refuses that while somebody, or a virus scanner, reads the old one."""
    for tries_left in range(50, -1, -1):
        try:
            source.replace(target)
            return
        except PermissionError:
            if not WINDOWS or not tries_left:
                raise
            time.sleep(0.02)


def write_private(path: Path, text: str) -> None:
    """Write a whole file or nothing, readable only by this person."""
    temporary = path.with_name(f".{uuid.uuid4().hex}.tmp")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Processes


def running(pid: int) -> bool:
    if WINDOWS:  # os.kill(pid, 0) is Ctrl+C there
        handle = _kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5  # it exists, and it is not ours
        try:
            return _kernel.WaitForSingleObject(wintypes.HANDLE(handle), 0) == 258
        finally:
            _kernel.CloseHandle(wintypes.HANDLE(handle))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def descendants(pid: int) -> list[int]:
    """What a process started, and what that started. Not the browser: it may be the person's own."""
    if WINDOWS:
        command = [*POWERSHELL, "Get-CimInstance Win32_Process | ForEach-Object { "
                   "\"$($_.ProcessId) $($_.ParentProcessId) $([long]$_.CreationDate.Ticks) $($_.Name)\" }"]
    else:
        command = ["ps", "-A", "-o", "pid=,ppid=,comm="]
    try:
        table = subprocess.run(command, **TEXT, capture_output=True, check=False).stdout
    except OSError:
        return []
    born: dict[int, int] = {}
    children: dict[int, list[int]] = {}
    for line in table.splitlines():
        fields = line.split(None, 3 if WINDOWS else 2)
        if len(fields) < 3 or not fields[0].isdigit() or not fields[1].isdigit():
            continue
        if "chrome" in Path(fields[-1]).name.lower():
            continue
        child = int(fields[0])
        born[child] = int(fields[2]) if WINDOWS else 0
        children.setdefault(int(fields[1]), []).append(child)
    found: list[int] = []
    pending = [pid]
    while pending:
        parent = pending.pop()
        for child in children.get(parent, []):
            # Windows keeps the number of a parent that is long gone, and gives it to somebody else.
            if born[child] >= born.get(parent, 0):
                found.append(child)
                pending.append(child)
    return found


# --------------------------------------------------------------------------
# Chrome


def chrome(env: dict[str, str]) -> str | None:
    """Where Google Chrome is, or None."""
    if MAC:
        places = [Path(folder) / "Google Chrome.app/Contents/MacOS/Google Chrome"
                  for folder in ("/Applications", Path.home() / "Applications")]
    elif WINDOWS:
        folders = (env.get(name) for name in ("PROGRAMFILES", "PROGRAMW6432", "PROGRAMFILES(X86)", "LOCALAPPDATA"))
        places = [Path(folder) / "Google/Chrome/Application/chrome.exe" for folder in folders if folder]
    else:
        found = (shutil.which(name, path=env.get("PATH")) for name in ("google-chrome-stable", "google-chrome"))
        places = [Path("/opt/google/chrome/chrome"), *(Path(place) for place in found if place)]
    return next((str(place) for place in places if place.is_file() and os.access(place, os.X_OK)), None)


def profile_in_use(folder: Path) -> bool:
    """Whether a browser has this profile folder open."""
    if WINDOWS:
        return (folder / "lockfile").exists()  # Windows deletes it when that browser ends
    try:
        holder = os.readlink(folder / "SingletonLock").rpartition("-")[2]
    except OSError:
        return False
    return holder.isdigit() and running(int(holder))


def in_mac_sandbox() -> bool:
    """Antigravity leaves no variable behind that says so, but macOS knows."""
    if not MAC:
        return False
    import ctypes

    try:
        return ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0) == 1
    except (AttributeError, OSError):
        return False


def open_in_chrome(url: str) -> bool:
    if MAC:
        return subprocess.run(["/usr/bin/open", "-a", "Google Chrome", url], check=False).returncode == 0
    program = chrome(dict(os.environ))
    if not program:
        return False
    subprocess.Popen([program, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


# --------------------------------------------------------------------------
# The clipboard

# Asks macOS how often the clipboard has changed, which does not reveal what is on it.
CLIPBOARD_JS = """
ObjC.import('AppKit');
function run([seen, seconds]) {
  const board = $.NSPasteboard.generalPasteboard, end = Date.now() + Number(seconds) * 1000;
  while (String(board.changeCount) === seen && Date.now() < end) delay(0.4);
  return String(board.changeCount);
}
"""


# wl-paste and xclip also fail when nothing, or only a picture, was copied. They still work then.
NO_TEXT = re.compile(r"nothing is copied|no owner for|cannot convert|not available", re.I)


def clipboard() -> str:
    if MAC:
        readers = [["/usr/bin/pbpaste"]]
    elif WINDOWS:
        readers = [[*POWERSHELL, "Get-Clipboard -Raw"]]
    else:
        readers = [["wl-paste", "--no-newline"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-b", "-o"]]
    attempted = False
    for reader in readers:
        if not shutil.which(reader[0]):
            continue
        attempted = True
        try:
            result = subprocess.run(reader, **TEXT, capture_output=True, check=False)
        except OSError:
            continue
        if result.returncode == 0:
            return result.stdout
        if NO_TEXT.search(result.stderr or ""):
            return ""
    if attempted:
        raise OSError("all available clipboard readers failed")
    raise OSError("nothing on this computer can read the clipboard. Install `xclip` (or `wl-clipboard`)")


def clipboard_change(seen: str, seconds: float) -> str:
    """Wait until something new is copied, and return a mark that changes with every copy."""
    if MAC:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", CLIPBOARD_JS, seen, f"{seconds:.1f}"],
            **TEXT, capture_output=True, check=False,
        )
        if result.returncode:
            raise OSError("the clipboard could not be watched")
        return result.stdout.strip()
    end = time.monotonic() + seconds
    while True:
        mark = (str(ctypes.windll.user32.GetClipboardSequenceNumber()) if WINDOWS
                else hashlib.sha256(clipboard().encode()).hexdigest())
        if mark != seen or time.monotonic() >= end:
            return mark
        time.sleep(0.4)
