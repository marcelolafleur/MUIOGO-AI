"""MUIOGO-AI uninstaller (macOS, Linux and Windows).

MOVES the installation aside; it deletes NOTHING. The workspace is renamed to
<workspace>.removed-<timestamp>, and the few files that live outside it (the world
record, the muiogo-ai launcher, this port's server files) are moved INTO that
renamed folder. When you have checked that nothing you need is inside, delete it
yourself.

Never touched: the shared registry (~/.muiogo/og-state), other worlds
(~/.muiogo/worlds/live.json and friends), your own checkouts, and any `muiogo`
command you installed yourself.

Run it through its launcher, which finds a Python first:
  macOS, Linux : ./scripts/uninstall.sh [options]
  Windows      : powershell -ExecutionPolicy Bypass -File .\\scripts\\uninstall.ps1 [options]

Standard library only, Python 3.8 or newer.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (BOLD, DIM, GREEN, RED, RESET, WINDOWS, YELLOW, port_open,  # noqa: E402
                     prompt_yn, same_dir, stop_tree)

SELF = (r"powershell -ExecutionPolicy Bypass -File .\scripts\uninstall.ps1" if WINDOWS
        else "./scripts/uninstall.sh")

HELP = """MUIOGO-AI uninstaller (macOS, Linux and Windows).

MOVES the installation aside; it deletes NOTHING. The workspace is
renamed to <workspace>.removed-<timestamp>, and the few files that live
outside it (the world record, the muiogo-ai launcher, this port's server
files) are moved INTO that renamed directory. When you have checked that
nothing you need is inside, delete it yourself.

Never touched: the shared registry (~/.muiogo/og-state), other worlds
(~/.muiogo/worlds/live.json and friends), your own checkouts, and any
`muiogo` command you installed yourself.

Usage:
  {self} [options]
Options:
  --dest DIR    The workspace to remove (default: the installation the
                muiogo-ai launcher points at)
  -y, --yes     Don't ask before moving
  -h, --help    This message
"""

HOME = Path.home()
STATE_ROOT = HOME / ".muiogo"
WORLD_FILE = STATE_ROOT / "worlds" / "runtime.json"   # legacy: old installs registered here
ACTIVE_FILE = STATE_ROOT / "active"
LAUNCHER_DIR = HOME / ".local" / "bin"
# The installer writes muiogo-ai (a shell script) on macOS and Linux and muiogo-ai.cmd
# (a batch file) on Windows.
LAUNCHERS = ((LAUNCHER_DIR / "muiogo-ai.cmd", LAUNCHER_DIR / "muiogo-ai") if WINDOWS
             else (LAUNCHER_DIR / "muiogo-ai",))
DEFAULT_PORT = 5102


# ── output ────────────────────────────────────────────────────────────────────

def moved(text):
    print(f"  {GREEN}[MOVED]{RESET} {text}", flush=True)


def info(text):
    print(f"  {DIM}{text}{RESET}", flush=True)


def left(text):
    print(f"  {YELLOW}[LEFT]{RESET}  {text}", flush=True)


def die(text):
    print(f"{RED}ERROR:{RESET} {text}", file=sys.stderr, flush=True)
    sys.exit(1)


# ── reading the installation ──────────────────────────────────────────────────

def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return None


def json_workspace(path):
    data = read_json(path)
    return (data or {}).get("workspace") or ""


def unquote(value):
    """A value as the launcher wrote it, without its quoting.

    The POSIX launcher shell-quotes its paths (shlex.quote). The Windows one wraps the
    whole assignment in set "NAME=value"; the value may still carry shlex's single
    quotes, since the same quoting is applied there. Backslashes in an unquoted
    Windows path are kept as they are.
    """
    value = value.strip()
    if value[:1] in ("'", '"'):
        try:
            parts = shlex.split(value, posix=True)
            if len(parts) == 1:
                return parts[0]
        except ValueError:
            pass
        return value.strip("'\"")
    return value


def launcher_values(path):
    """The NAME=value lines of a generated launcher, either form, as a dict."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return {}
    text = None
    # The client writes the Windows launcher in the console (OEM) code page, which cmd.exe reads;
    # older launchers are UTF-8 or the ANSI code page.
    import locale
    for enc in (("utf-8", "oem", locale.getpreferredencoding(False)) if WINDOWS else ("utf-8",)):
        try:
            text = raw.decode(enc)
            break
        except (LookupError, UnicodeDecodeError, TypeError):
            continue
    if text is None:
        text = raw.decode("latin-1", errors="replace")
    values = {}
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r'^set\s+"(MUIOGO_[A-Z_]+)=(.*)"$', line, re.I)    # Windows: set "N=v"
        if m:
            values.setdefault(m.group(1).upper(), unquote(m.group(2)))
            continue
        m = re.match(r"^(MUIOGO_[A-Z_]+)=(.*)$", line)                  # POSIX: N=v
        if m:
            values.setdefault(m.group(1), unquote(m.group(2)))
    return values


def find_launcher():
    for path in LAUNCHERS:
        if path.is_file():
            return path
    return None


def launcher_dest(launcher):
    """The workspace the launcher's baked-in manifest names, or ''. This is how an
    installation is found -- no registry involved."""
    if launcher is None:
        return ""
    wf = launcher_values(launcher).get("MUIOGO_WORLD_FILE", "")
    if not wf or not Path(wf).is_file():
        return ""
    return json_workspace(wf)


def inside(path, folder):
    """Whether `path` is `folder` or lies under it, by name (either may no longer exist)."""
    p = os.path.normcase(os.path.realpath(str(path)))
    f = os.path.normcase(os.path.realpath(str(folder)))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def human_size(path):
    """Total size of a folder, as `du -sh` would show it ('?' if it cannot be read)."""
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                try:
                    st = os.lstat(os.path.join(root, name))
                    blocks = getattr(st, "st_blocks", None)     # disk use, as du counts it
                    total += blocks * 512 if blocks is not None else st.st_size
                except OSError:
                    pass
    except OSError:
        return "?"
    size = float(total)
    for unit in ("B", "K", "M", "G", "T"):
        if size < 1024 or unit == "T":
            return f"{size:.0f}{unit}" if unit == "B" or size >= 10 else f"{size:.1f}{unit}"
        size /= 1024
    return "?"


def stamp():
    return time.strftime("%Y%m%d-%H%M%S")


def write_active(text):
    with open(ACTIVE_FILE, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def move(src, dst):
    """Move one small file (a record, the launcher, a pid file) to dst, never over an
    existing file. True when it moved."""
    if os.path.lexists(str(dst)):
        print(f"  {RED}could not move {src}: {dst} already exists{RESET}", file=sys.stderr)
        return False
    try:
        shutil.move(str(src), str(dst))
        return True
    except OSError as e:
        print(f"  {RED}could not move {src}: {e}{RESET}", file=sys.stderr)
        return False


# ── stopping this installation's server ───────────────────────────────────────

def recorded_pidfiles(dest, og_home, port):
    """Pid files this installation's server may have left, most specific first.

    The installer records port-<PORT>.pid; the muiogo client records
    <checkout-tag>-<PORT>.pid. Both live in the installation's own servers/ folder;
    the shared ~/.muiogo/servers is checked only for installs made before that.
    """
    seen, found = set(), []
    folders = [Path(og_home) / "servers", Path(dest) / "servers"]
    for folder in folders:
        for candidate in [folder / f"port-{port}.pid"] + sorted(folder.glob(f"*-{port}.pid")):
            key = os.path.normcase(str(candidate))
            if key not in seen and candidate.is_file():
                seen.add(key)
                found.append(candidate)
    legacy = STATE_ROOT / "servers" / f"port-{port}.pid"
    if not found and legacy.is_file():
        found.append(legacy)
    return found


def read_pid(path):
    try:
        return int(Path(path).read_text(encoding="utf-8", errors="replace").strip())
    except (OSError, ValueError):
        return None


def wait_port_closed(port, seconds=10):
    deadline = time.time() + seconds
    while time.time() < deadline and port_open(port):
        time.sleep(0.5)


def listening_pid(port):
    """The pid listening on `port`, from lsof (macOS, Linux) or netstat (Windows), or None."""
    if shutil.which("lsof"):
        try:
            r = subprocess.run(["lsof", "-ti", f":{port}"], capture_output=True, text=True)
        except OSError:
            return None
        first = (r.stdout or "").split()
        return int(first[0]) if first and first[0].isdigit() else None
    if WINDOWS:
        # Columns: proto, local address, foreign address, state, pid. The state word is
        # translated on non-English Windows, so a listening socket is recognised by its
        # foreign address instead (0.0.0.0:0 or [::]:0).
        try:
            r = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True)
        except OSError:
            return None
        for line in (r.stdout or "").splitlines():
            cols = line.split()
            if (len(cols) >= 5 and cols[0].upper() == "TCP" and cols[1].endswith(f":{port}")
                    and cols[2] in ("0.0.0.0:0", "[::]:0") and cols[-1].isdigit()):
                return int(cols[-1])
    return None


def stop_server(dest, og_home, port, assume_yes):
    pidfiles = recorded_pidfiles(dest, og_home, port)
    if pidfiles:
        pid = read_pid(pidfiles[0])
        # Only a server that is actually answering is stopped: a pid file left by a
        # server that already exited may name a process that is now something else.
        if pid and port_open(port):
            stop_tree(pid)
            wait_port_closed(port)
            info(f"stopped the server on port {port}")
        return
    if not port_open(port):
        return
    pid = listening_pid(port)
    if pid:
        # An unrecorded process on this port might not be ours to kill.
        if prompt_yn(f"A process (pid {pid}) is listening on port {port} — stop it?",
                     assume_yes=assume_yes):
            if WINDOWS:
                stop_tree(pid)
            else:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            wait_port_closed(port)
            info(f"stopped pid {pid}")
    elif WINDOWS:
        info(f"something is answering on port {port}; if it is this installation's server, "
             "close it first or the folder cannot be moved")


# ── main ──────────────────────────────────────────────────────────────────────

def parse_args(argv):
    dest, yes = "", False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--dest":
            if i + 1 >= len(argv):
                print("Option --dest needs a value (see --help)", file=sys.stderr)
                sys.exit(1)
            dest = argv[i + 1]
            i += 2
            continue
        if a in ("-y", "--yes"):
            yes = True
        elif a in ("-h", "--help"):
            print(HELP.format(self=SELF), end="")
            sys.exit(0)
        else:
            print(f"Unknown option: {a} (see --help)", file=sys.stderr)
            sys.exit(1)
        i += 1
    return dest, yes


def handle_stale_record(dest, assume_yes):
    """A legacy record pointing at a workspace that is gone is all that is left to clean
    up. Moved aside, not deleted, like everything else here."""
    left(f"the registered workspace {dest} no longer exists — only the stale record remains")
    if not prompt_yn("Move the stale world record aside?", assume_yes=assume_yes):
        print("  Nothing moved.")
        return 0
    stale = Path(f"{WORLD_FILE}.stale-{stamp()}")
    if move(WORLD_FILE, stale):
        moved(f"world record -> {stale}")
    if ACTIVE_FILE.is_file() and "".join(ACTIVE_FILE.read_text(errors="replace").split()) == "runtime":
        if (STATE_ROOT / "worlds" / "live.json").is_file():
            write_active("live\n")
            moved("active world: runtime -> live")
        else:
            target = Path(f"{stale}.active")
            if move(ACTIVE_FILE, target):
                moved(f"active pointer -> {target}")
    return 0


def main(argv=None):
    dest_arg, assume_yes = parse_args(sys.argv[1:] if argv is None else argv)
    launcher = find_launcher()

    # ── find the installation ──
    from_registry = False
    dest = dest_arg
    if not dest:
        dest = launcher_dest(launcher)
        if not dest and WORLD_FILE.is_file():
            dest = json_workspace(WORLD_FILE)
            if not dest:
                die(f"could not read a workspace path from {WORLD_FILE}")
            from_registry = True
        if not dest and (HOME / "muiogoai" / "manifest.json").is_file():
            dest = str(HOME / "muiogoai")
        if not dest:
            die("no installation found (no launcher, no legacy record, nothing at ~/muiogoai) — pass --dest")
    dest = Path(os.path.abspath(os.path.expanduser(dest)))

    if not dest.is_dir():
        if from_registry:
            return handle_stale_record(dest, assume_yes)
        die(f"no such directory: {dest}")
    if not ((dest / "manifest.json").is_file() or (dest / "MUIOGO").is_dir()):
        die(f"{dest} does not look like a MUIOGO-AI installation (no manifest.json, no MUIOGO/) — refusing")

    # The registered world and the target must agree, or --dest names one
    # installation while the record we would move belongs to another.
    world_matches = False
    if WORLD_FILE.is_file():
        reg_ws = json_workspace(WORLD_FILE)
        world_matches = bool(reg_ws) and os.path.exists(reg_ws) and same_dir(reg_ws, dest)

    manifest = read_json(dest / "manifest.json") or {}
    muiogo = manifest.get("muiogo") if isinstance(manifest.get("muiogo"), dict) else {}
    try:
        port = int(muiogo.get("port") or DEFAULT_PORT)
    except (TypeError, ValueError):
        port = DEFAULT_PORT

    # Where this installation keeps its server state: its OG home (the workspace
    # unless the installer was given --og-home), as the manifest or launcher records it.
    lv = launcher_values(launcher) if launcher else {}
    launcher_is_ours = bool(lv.get("MUIOGO_WORLD_FILE")) and inside(lv["MUIOGO_WORLD_FILE"], dest)
    og_home = dest
    if muiogo.get("og_state_dir"):
        og_home = Path(muiogo["og_state_dir"]).parent
    elif launcher_is_ours and lv.get("MUIOGO_HOME"):
        og_home = Path(lv["MUIOGO_HOME"])

    print()
    print(f"  {BOLD}This moves the installation aside; nothing is deleted.{RESET}")
    info(f"workspace : {dest} ({human_size(dest)})")
    info(f"port      : {port}")
    if world_matches:
        info(f"world     : runtime ({WORLD_FILE})")
    if not prompt_yn("Move this installation aside now?", assume_yes=assume_yes):
        print("  Nothing moved.")
        return 0

    # ── stop the server (this installation's only) ──
    stop_server(dest, og_home, port, assume_yes)

    # ── move everything aside ──
    trash = dest.parent / f"{dest.name}.removed-{stamp()}"
    if trash.exists():
        die(f"{trash} already exists — try again in a second")
    # A folder that is any program's current folder cannot be renamed on Windows,
    # this one included.
    if inside(os.getcwd(), dest):
        os.chdir(str(HOME))
    try:
        os.rename(str(dest), str(trash))
    except OSError as e:
        hint = (" Close any window, terminal or program that is using files inside it, "
                "then run this again." if WINDOWS else "")
        die(f"could not move {dest} aside ({e.strerror or e}).{hint}")
    moved(f"{dest} -> {trash}")

    hold = trash / "uninstalled-state"
    hold.mkdir(parents=True, exist_ok=True)
    if WORLD_FILE.is_file():
        if world_matches:
            if move(WORLD_FILE, hold / "runtime.json"):
                moved(f"world record -> {hold / 'runtime.json'}")
        else:
            left(f"{WORLD_FILE} points at a different workspace — left in place")
    if launcher is not None and launcher.is_file():
        # Only if it is ours: a generated launcher names this workspace inside.
        if launcher_is_ours or (not lv.get("MUIOGO_WORLD_FILE") and launcher_mentions(launcher, dest, trash)):
            target = hold / f"{launcher.name}.launcher"
            if move(launcher, target):
                moved(f"launcher -> {target}")
        else:
            left(f"{launcher} does not reference this workspace — left in place")
    servers = STATE_ROOT / "servers"
    if servers.is_dir():
        for f in sorted(servers.glob(f"port-{port}.*")):
            if move(f, hold / f.name):
                moved(f"{f.name} -> {hold}{os.sep}")

    # ── the active pointer ──
    # Only rewritten when it names the world being removed; anything else is the
    # user's own selection and stays.
    if (ACTIVE_FILE.is_file() and world_matches
            and "".join(ACTIVE_FILE.read_text(errors="replace").split()) == "runtime"):
        if (STATE_ROOT / "worlds" / "live.json").is_file():
            write_active("live\n")
            moved("active world: runtime -> live")
        elif move(ACTIVE_FILE, hold / "active"):
            moved(f"active pointer -> {hold / 'active'} (no other world to point at)")

    print()
    print(f"  {BOLD}Done. Nothing was deleted.{RESET}")
    info(f"Everything is in: {trash}")
    info("Check it, then delete it yourself when you are sure, e.g.:")
    if WINDOWS:
        print(f"  {DIM}PS> Remove-Item -Recurse -Force '{trash}'{RESET}")
    else:
        print(f"  {DIM}$ rm -rf {shlex.quote(str(trash))}{RESET}")
    info(f"Untouched: {STATE_ROOT / 'og-state'}, other worlds, your checkouts, your own muiogo command.")
    return 0


def launcher_mentions(launcher, dest, trash):
    """Fallback ownership test for a launcher whose world file could not be read: it
    names this workspace (by its old or new name) followed by a path separator or quote."""
    try:
        raw = Path(launcher).read_bytes()
        text = None
        for enc in (("utf-8", "oem") if WINDOWS else ("utf-8",)):
            try:
                text = raw.decode(enc)
                break
            except (LookupError, UnicodeDecodeError):
                continue
        text = text if text is not None else raw.decode("utf-8", errors="replace")
    except OSError:
        return False
    if WINDOWS:
        text = text.lower()
    for folder in (str(dest), str(trash)):
        f = folder.lower() if WINDOWS else folder
        if re.search(re.escape(f) + r"""(?=[\\/'"\s]|$)""", text, re.M):
            return True
    return False


if __name__ == "__main__":
    sys.exit(main())
