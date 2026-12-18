"""Shared helpers for MUIOGO-AI's installers (install.py, install_skills.py, uninstall.py).

Standard library only: the installers run before any environment exists, through the thin
launchers scripts/*.sh (macOS, Linux) and scripts/*.ps1 (Windows), which only find a Python
(uv's, or the system's) and hand over. Everything platform-specific lives here, so the
installers themselves read the same on every system.
"""
from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = os.name == "nt"

# ── output ────────────────────────────────────────────────────────────────────


def _setup_console():
    """Colour and box characters only where the console can show them."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    if WINDOWS:
        os.system("")          # switches the Windows console into ANSI mode (Windows 10+)
    try:
        "─═".encode(sys.stdout.encoding or "ascii")
        boxes = ("─", "═")
    except (UnicodeEncodeError, LookupError):
        boxes = ("-", "=")
    colour = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None
    return boxes, colour


(_THIN, _THICK), _COLOUR = _setup_console()


def _c(code):
    return code if _COLOUR else ""


BOLD, DIM, RED, GREEN, YELLOW, RESET = (_c(c) for c in (
    "\033[1m", "\033[2m", "\033[91m", "\033[92m", "\033[93m", "\033[0m"))


# Two kinds of output. Details ([PASS] lines, paths, commands) go to the log file always, and to
# the screen only when VERBOSE is on. A command that prints a short summary instead (install.py
# without --verbose) turns VERBOSE off; warnings and notes are then collected in NOTES and shown
# under the summary line they belong to. Every other command keeps VERBOSE on.
VERBOSE = True
NOTES: list = []
_LOG = {"file": None, "buffer": []}


def log_to(path):
    """Start writing every detail to `path` (appending), including what came before."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a", encoding="utf-8", errors="replace")
    fh.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    for line in _LOG["buffer"]:
        fh.write(line + "\n")
    fh.flush()
    _LOG["file"], _LOG["buffer"] = fh, []
    return path


def _strip(text):
    import re
    return re.sub(r"\033\[[0-9;]*m", "", text)


def log_line(text):
    clean = _strip(str(text))
    if _LOG["file"]:
        _LOG["file"].write(clean + "\n")
        _LOG["file"].flush()
    else:
        _LOG["buffer"].append(clean)


def detail(text=""):
    """A line for the log, and for the screen in verbose mode."""
    log_line(text)
    if VERBOSE:
        print(text, flush=True)


def take_notes():
    out = list(NOTES)
    NOTES.clear()
    return out


def hr():
    detail(_THIN * 62)


def hr_thick():
    detail(_THICK * 62)


def section(title):
    detail()
    hr()
    detail(f"  {BOLD}{title}{RESET}")
    hr()


def _line(tag, colour, text, detail_text=""):
    tail = f"  {DIM}({detail_text}){RESET}" if detail_text else ""
    detail(f"  {colour}[{tag}]{RESET} {text}{tail}")
    if not VERBOSE and tag in ("WARN", "FAIL"):
        NOTES.append(f"{text}" + (f" ({detail_text})" if detail_text else ""))


def ok(text, detail_text=""):
    _line("PASS", GREEN, text, detail_text)


def warn(text, detail_text=""):
    _line("WARN", YELLOW, text, detail_text)


def fail(text, detail_text=""):
    _line("FAIL", RED, text, detail_text)


def skip(text, detail_text="already done"):
    _line("SKIP", YELLOW, text, detail_text)


def note(text):
    detail(f"        {text}")
    if not VERBOSE:
        NOTES.append(f"  {text}")


def show_cmd(text):
    detail(f"  {DIM}$ {text}{RESET}")
    if not VERBOSE:
        NOTES.append(f"  {text}")


# ── questions ─────────────────────────────────────────────────────────────────


def ask(prompt):
    """A line typed by the person at the keyboard, or None when nobody can answer.

    Reads the terminal even when stdin is a pipe (as under `curl | sh`); with no
    terminal at all the caller's default decides, and nothing is guessed.
    """
    if sys.stdin and sys.stdin.isatty():
        try:
            return input(prompt)
        except EOFError:
            return None
    if not WINDOWS:
        try:
            with open("/dev/tty", "r+") as tty:
                tty.write(prompt)
                tty.flush()
                line = tty.readline()
                return line.rstrip("\n") if line else None
        except OSError:
            return None
    return None


def prompt_yn(prompt, default=False, assume_yes=False):
    """Yes/no. --yes answers yes; with no terminal the default stands."""
    opts = "[Y/n]" if default else "[y/N]"
    if assume_yes:
        print(f"  {prompt} {opts} {DIM}(auto: yes){RESET}")
        return True
    print()
    print("  >>> YOUR TURN <<<")
    while True:
        ans = ask(f"  {prompt} {opts} ")
        if ans is None:
            return default
        ans = ans.strip().lower()
        if not ans:
            return default
        if ans in ("y", "yes"):
            return True
        if ans in ("n", "no"):
            return False
        print("  Please answer Y or N.")


# ── paths ─────────────────────────────────────────────────────────────────────


def expand(path):
    """~ and relative paths, made absolute (a relative answer means 'relative to here')."""
    return Path(os.path.expanduser(str(path))).absolute()


def same_dir(a, b):
    """Two paths naming one directory (case-insensitive filesystems, links)."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def venv_python(root):
    """The interpreter inside <root>/.venv on this system, or None."""
    for rel in ("Scripts/python.exe", "bin/python") if WINDOWS else ("bin/python", "Scripts/python.exe"):
        candidate = Path(root) / ".venv" / rel
        if candidate.exists():
            return candidate
    return None


def venv_python_path(root):
    """Where <root>/.venv's interpreter lives on this system (whether or not it exists yet)."""
    return Path(root) / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def venv_command(root, name):
    """A console script inside <root>/.venv, or None."""
    for candidate in (Path(root) / ".venv" / "Scripts" / f"{name}.exe", Path(root) / ".venv" / "bin" / name):
        if candidate.exists():
            return candidate
    return None


def free_mb(path):
    """Free space (MB) on the disk that holds `path` or its nearest existing parent."""
    p = Path(path)
    while not p.exists() and p.parent != p:
        p = p.parent
    try:
        return shutil.disk_usage(p).free // (1024 * 1024)
    except OSError:
        return None


def git_toplevel(path):
    r = run(["git", "-C", str(path), "rev-parse", "--show-toplevel"], capture=True, check=False)
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def git_ref(path, short=8):
    if not path:
        return None
    r = run(["git", "-C", str(path), "rev-parse", f"--short={short}", "HEAD"], capture=True, check=False)
    return r.stdout.strip() or None


# ── processes ─────────────────────────────────────────────────────────────────

ENV_MARKERS = ("VIRTUAL_ENV", "CONDA_DEFAULT_ENV", "CONDA_PREFIX", "CONDA_SHLVL", "PYTHONHOME",
               "PYTHONPATH", "UV_PROJECT_ENVIRONMENT")


def clean_env(extra=None):
    """This process's environment without an active venv/conda (the component installers
    refuse or misbehave inside one), plus `extra`."""
    env = {k: v for k, v in os.environ.items() if k not in ENV_MARKERS}
    if extra:
        env.update({k: str(v) for k, v in extra.items()})
    return env


def run(cmd, *, cwd=None, env=None, capture=False, check=True, log=None, timeout=None):
    """Run a command; `log` appends its output to a file instead of the screen."""
    kwargs = dict(cwd=str(cwd) if cwd else None, env=env, timeout=timeout)
    if log is not None:
        with open(log, "a", encoding="utf-8", errors="replace") as fh:
            r = subprocess.run([str(c) for c in cmd], stdout=fh, stderr=subprocess.STDOUT, **kwargs)
    elif capture:
        r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", **kwargs)
    else:
        r = subprocess.run([str(c) for c in cmd], **kwargs)
    if check and r.returncode != 0:
        raise subprocess.CalledProcessError(r.returncode, cmd, getattr(r, "stdout", None))
    return r


def spawn(cmd, *, cwd=None, env=None, log=None):
    """Start a process in its own group, so it and its children can be stopped together."""
    out = open(log, "a", encoding="utf-8", errors="replace") if log else subprocess.DEVNULL
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
    try:
        return subprocess.Popen([str(c) for c in cmd], cwd=str(cwd) if cwd else None, env=env,
                                stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kwargs)
    finally:
        if out is not subprocess.DEVNULL:
            out.close()          # the child has its own copy of the handle


def stop_tree(pid):
    """Stop a process and everything it started. Quiet: it may already be gone."""
    if not pid:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError, OSError):
        pgid = None
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            if pgid is not None and pgid != os.getpgid(0):
                os.killpg(pgid, sig)
            else:
                os.kill(pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            return
        for _ in range(20):
            try:
                os.kill(pid, 0)
            except (ProcessLookupError, OSError):
                return
            time.sleep(0.25)


def port_open(port, host="127.0.0.1"):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex((host, int(port))) == 0


# ── network ───────────────────────────────────────────────────────────────────


def download(url, dest, *, attempts=3):
    """Fetch `url` to `dest`, retrying a flaky network. curl where it exists (macOS, Linux and
    Windows 10+ all ship it, with the system's certificates); Python's own client otherwise."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(1, attempts + 1):
        curl = shutil.which("curl")
        try:
            if curl:
                r = subprocess.run([curl, "-fsSL", "--retry", "2", "-o", str(dest), url],
                                   capture_output=True, text=True)
                if r.returncode == 0 and dest.exists():
                    return dest
                last = (r.stderr or "").strip() or f"curl exit {r.returncode}"
            else:
                import urllib.request
                with urllib.request.urlopen(url, timeout=120) as resp, open(dest, "wb") as fh:
                    shutil.copyfileobj(resp, fh)
                return dest
        except Exception as e:  # noqa: BLE001 -- retried, then reported
            last = str(e)
        time.sleep(2 * attempt)
    raise RuntimeError(f"could not download {url}: {last}")


def fetch_text(url, *, attempts=3):
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = download(url, Path(tmp) / "body", attempts=attempts)
        return path.read_text(encoding="utf-8")


def http_json(url, body=None, timeout=30):
    """GET (or POST `body` as JSON) to a local server; the parsed reply, or None."""
    import json
    import urllib.error
    import urllib.request
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode() or "null")
    except (urllib.error.URLError, ValueError, OSError):
        return None


def http_upload(url, file_path, field="file", timeout=300):
    """POST one file as multipart/form-data (MUIOGO's /uploadCase); the reply text or None."""
    import urllib.error
    import urllib.request
    import uuid
    boundary = uuid.uuid4().hex
    name = Path(file_path).name
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
            "Content-Type: application/zip\r\n\r\n").encode()
    body = head + Path(file_path).read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode(errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return f"upload failed: {e}"


# ── uv ────────────────────────────────────────────────────────────────────────


def find_uv():
    """uv on PATH or in the places its installer puts it."""
    found = shutil.which("uv")
    if found:
        return found
    home = Path.home()
    for candidate in (home / ".local" / "bin" / ("uv.exe" if WINDOWS else "uv"),
                      home / ".cargo" / "bin" / ("uv.exe" if WINDOWS else "uv")):
        if candidate.exists():
            return str(candidate)
    return None


def short(path):
    """A path as a person reads it: the home folder written as ~."""
    p, home = str(path), str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


def user_bin_dir():
    """Where per-user commands go: ~/.local/bin on every system (uv's own convention)."""
    return Path.home() / ".local" / "bin"


def on_path(directory, path_value=None):
    """Is `directory` on PATH? `path_value` is the user's own PATH when a launcher had to
    extend it to find uv, so the answer reflects the user's terminals, not this process."""
    parts = (path_value if path_value is not None else os.environ.get("PATH", "")).split(os.pathsep)
    return any(p and same_dir(p, directory) for p in parts if os.path.isdir(p))
