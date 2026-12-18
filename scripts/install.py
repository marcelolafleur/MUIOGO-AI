"""MUIOGO-AI installer: one code path for macOS, Linux and Windows.

Run it through the launcher for your system, which only finds a Python and hands over:
    macOS, Linux:  ./scripts/install.sh --country PHL
    Windows:       powershell -ExecutionPolicy Bypass -File .\\scripts\\install.ps1 --country PHL

It runs each component's own installer in turn, never reimplementing them:
    1. MUIOGO-AI    this repository: a runtime copy and its client environment
    2. MUIOGO       EAPD-DRB/MUIOGO scripts/install.sh or install.ps1 (app, solvers, demo data)
    3. OG model(s)  PSLmodels/OG-Core scripts/install.sh or install.ps1 (one environment per model)
    4. the link     ogclews-link scripts/setup.py (its own environment; registers the models)
    5. registration with MUIOGO, then a verification battery that must pass

and writes <workspace>/manifest.json and the `muiogo-ai` command. Re-running is safe: every
finished step is skipped, so a run that stopped part-way resumes where it left off. One
installation per machine.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _common as c  # noqa: E402

MUIOGO_INSTALLER = "https://raw.githubusercontent.com/EAPD-DRB/MUIOGO/main/scripts/install." + (
    "ps1" if c.WINDOWS else "sh")
OG_INSTALLER = "https://raw.githubusercontent.com/PSLmodels/OG-Core/master/scripts/install." + (
    "ps1" if c.WINDOWS else "sh")
OG_CATALOG = "https://raw.githubusercontent.com/PSLmodels/OG-Core/master/scripts/repos.json"
LINK_REPO = "https://github.com/marcelolafleur/ogclews-link.git"
MUIOGO_AI_REPO = "https://github.com/EAPD-DRB/MUIOGO-AI.git"
LAUNCHER = c.user_bin_dir() / ("muiogo-ai.cmd" if c.WINDOWS else "muiogo-ai")
THIS_REPO = Path(__file__).resolve().parent.parent
NEEDED_MB, TIGHT_MB = 5000, 8000
DEFAULT_PORT = 5102

GIT_HINT = ("Windows: winget install --id Git.Git -e   (then open a new PowerShell window)"
            if c.WINDOWS else
            "macOS: xcode-select --install      Linux (Debian/Ubuntu): sudo apt install git")

STEPS: list = []          # (name, state, detail) for the final report
CURRENT = ["preflight"]
CLEANUP: list = []        # temporary directories to remove at the end
SERVER: list = []         # the verification server we started, if any


# ── reporting ─────────────────────────────────────────────────────────────────


def record(name, state, detail=""):
    STEPS.append((name, state, str(detail)))


def report():
    """Every step's PASS/SKIP/FAIL: on screen with --verbose, and always in install.log."""
    c.detail()
    c.hr_thick()
    c.detail(f"  {c.BOLD}Install report{c.RESET}")
    c.hr_thick()
    for name, state, detail in STEPS:
        {"OK": c.ok, "SKIP": c.skip, "FAIL": c.fail}.get(state, c.warn)(name, detail)
    c.take_notes()


# The plain summary: one line per part, "label ....... result", details only with --verbose.
WIDTH = 52
OPEN = [False]          # a summary line has been started and waits for its result
SUMMARY: dict = {}      # result words the steps leave for their summary line


def begin(label):
    c.log_line(f">> {label}")
    if c.VERBOSE:
        return
    print(f"  {label} {'.' * max(3, WIDTH - len(label))} ", end="", flush=True)
    OPEN[0] = True


def end(result, colour=None):
    c.log_line(f"<< {result}")
    if c.VERBOSE:
        return
    print(f"{colour if colour is not None else c.GREEN}{result}{c.RESET}", flush=True)
    OPEN[0] = False
    for n in c.take_notes():
        if n.startswith("  "):
            print(f"         {n.strip()}")
        else:
            print(f"       {c.YELLOW}note:{c.RESET} {n}")


def say_notes():
    """Print waiting notes now, e.g. the reason for a question about to be asked."""
    for n in c.take_notes():
        print(f"      {n.strip()}" if n.startswith("  ") else f"  {c.YELLOW}note:{c.RESET} {n}")


def country_names(ai_dir, keys):
    """'Philippines' for og-phl / clews-phl, from the country's CLEWs manifest when there is one."""
    names = []
    for key in keys:
        iso = key.split("-", 1)[-1].upper()
        try:
            names.append(json.loads((ai_dir / "clews" / "countries" / f"{iso}.json").read_text())["name"])
        except (OSError, ValueError, KeyError):
            try:
                entry = og_catalog().get(f"og-{iso.lower()}") or {}
            except Stop:
                entry = {}
            names.append(entry.get("description") or iso)
    return ", ".join(names)


class Stop(Exception):
    """A step failed in a way the installation cannot continue from."""


def die(message):
    raise Stop(message)


class BadInput(Stop):
    """Something typed on the command line that cannot work; nothing was started."""


def step(number, title):
    c.detail()
    c.hr()
    c.detail(f"  {c.BOLD}Step {number} of 5: {title}{c.RESET}")
    c.hr()


def cleanup():
    for proc in SERVER:
        c.stop_tree(proc.pid)
    SERVER.clear()
    for path in CLEANUP:
        shutil.rmtree(path, ignore_errors=True)


# ── the installation's location ───────────────────────────────────────────────


def existing_install():
    """The one existing installation, found the way an installation is always found: through
    the launcher's baked-in manifest path. No launcher, or no manifest behind it: none."""
    if not LAUNCHER.exists():
        return None
    world = None
    raw = LAUNCHER.read_bytes()
    text = None
    for enc in (("utf-8", "oem") if c.WINDOWS else ("utf-8",)):     # strict UTF-8 first: a single-byte
                                                                     # code page never fails to decode
        try:
            text = raw.decode(enc)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    for line in (text or raw.decode("utf-8", errors="replace")).splitlines():
        line = line.strip()
        if line.lower().startswith('set "muiogo_world_file='):
            world = line.split("=", 1)[1].rstrip('"').strip("'")
        elif line.startswith("MUIOGO_WORLD_FILE="):
            import shlex
            parts = shlex.split(line.split("=", 1)[1])
            world = parts[0] if parts else None
        if world:
            break
    if not world or not Path(world).is_file():
        return None
    try:
        ws = json.loads(Path(world).read_text(encoding="utf-8")).get("workspace") or ""
    except (OSError, ValueError):
        return None
    return Path(ws) if ws and Path(ws).is_dir() else None


def looks_installed(path):
    p = Path(path)
    return (p / "manifest.json").is_file() or (p / "MUIOGO").is_dir() or (
        (p / "og-models").is_dir() and (p / "og-state").is_dir())


def choose_dest(args):
    existing = existing_install()
    if args.dest:
        dest = c.expand(args.dest)
        if existing and not (dest.exists() and c.same_dir(dest, existing)):
            die(f"an installation already exists at {existing}: one per machine.\n"
                f"       Run this again without --dest to repair it, or remove it first with the uninstaller.")
        return dest
    if existing:
        c.ok(f"existing installation: {existing}", "repairing or completing it")
        return existing
    default = Path.home() / "muiogoai"
    print()
    print("  >>> YOUR TURN <<<")
    print("  Everything installs into one folder: MUIOGO, the country models and about")
    print("  4 GB of data. The location is permanent: it cannot be moved later without")
    print("  reinstalling. Press Enter to accept the suggested folder, or type another.")
    answer = c.ask(f"  Install where? [{default}] ")
    if answer is None:
        die(f"no one could confirm the install folder; pass --dest (for example: --dest {default})")
    return c.expand(answer.strip() or default)


# ── steps ─────────────────────────────────────────────────────────────────────


def ask_countries(args):
    """A first install that names no countries asks which ones, showing what exists for each;
    Enter (or a run nobody answers, or --yes) means the Philippines."""
    if args.yes:
        args.country = "PHL"
        c.detail("  no countries given; --yes: the Philippines (PHL)")
        return
    print()
    print("  >>> YOUR TURN <<<")
    print("  Which countries should be set up? These are the ones covered so far:")
    print()
    for line in country_table(THIS_REPO):
        if line.lstrip().startswith("Install with"):     # the table's own footer is for --list
            break
        print(line)
    print("  Coupling needs both models. Codes can be typed in small or capital letters.")
    print()
    while True:
        answer = c.ask("  Type their codes separated by commas (for example PHL,ETH), 'none' for MUIOGO only,\n"
                       "  or press Enter for PHL: ")
        if answer is None:              # no one at the keyboard
            args.country = "PHL"
            return
        answer = answer.strip().upper().replace(" ", "") or "PHL"
        if answer == "NONE":
            args.og = "none"
            return
        args.country = answer
        _COUNTRIES.clear()
        try:
            resolve_countries(args, THIS_REPO)
            return
        except BadInput:
            print(f"  '{answer}' has a code that is not in the table above. Please try again.")
            c.take_notes()


def keep_what_is_installed(args, dest):
    """A re-run that names no models keeps checking the ones this installation already has."""
    try:
        m = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    og = [x["key"] for x in m.get("og_models", []) if x.get("key")]
    clews = [x["key"] for x in m.get("clews_cases", []) if x.get("key")]
    args.og = ",".join(og) or None
    args.clews = ",".join(clews) or None
    c.detail(f"  re-checking what is installed: OG {args.og or 'none'}; CLEWs {args.clews or 'none'}")


def preflight(args):
    CURRENT[0] = "preflight"
    c.section("Preflight")
    if not shutil.which("git"):
        die(f"git is required and was not found. Install it, then run this again.\n       {GIT_HINT}")
    if any(k in os.environ for k in ("VIRTUAL_ENV", "CONDA_DEFAULT_ENV")):
        c.warn("an active venv or conda environment was found",
               "the component installers run without it")
    dest = choose_dest(args)
    if args.port is None:       # repairing keeps the installation's own port; a new one gets 5102
        try:
            args.port = int(json.loads((dest / "manifest.json").read_text(encoding="utf-8"))["muiogo"]["port"])
        except (OSError, ValueError, KeyError, TypeError):
            args.port = DEFAULT_PORT
    if c.port_open(args.port):
        die(f"port {args.port} is already in use. Stop whatever is using it (if it is this installation's "
            f"own server: muiogo-ai stop), or choose another port with --port (for example --port {args.port + 10}).")
    if dest.is_dir() and any(dest.iterdir()) and not looks_installed(dest):
        c.warn(f"{dest} already exists and does not look like a MUIOGO-AI installation:")
        for entry in sorted(dest.iterdir())[:5]:
            c.note(entry.name)
        say_notes()
        if not c.prompt_yn("Install into it anyway?", False, args.yes):
            print("      Nothing installed. Pick another folder with --dest, or run again and type one.")
            sys.exit(0)
    free = c.free_mb(dest)
    if free is not None:
        if free < NEEDED_MB:
            die(f"only {free // 1024} GB free for {dest}: a full install needs about 4 GB, plus room to work.")
        if free < TIGHT_MB:
            c.warn(f"{free // 1024} GB free", "enough to install, but tight for model runs")
    if c.WINDOWS and len(str(dest)) > 60:
        c.warn(f"long install path ({len(str(dest))} characters)",
               "Windows limits paths to 260 characters; a short folder such as C:\\muiogoai is safer")
    if dest.exists() and c.same_dir(dest, THIS_REPO):
        die(f"the install folder and this repository are the same folder ({dest}).\n"
            "       Installing here would put MUIOGO, the models and about 4 GB of data inside the git\n"
            "       checkout, where `git clean` could delete them. Pick another folder with --dest.")
    dest.mkdir(parents=True, exist_ok=True)
    dest = dest.resolve()
    tree = c.git_toplevel(dest)
    if tree:
        c.warn(f"{dest} is inside the git repository at {tree}")
        c.note("Model data does not belong in a checkout: `git clean -fdx` there would delete it.")
        say_notes()
        if not c.prompt_yn("Install into a git working tree anyway?", False, args.yes):
            print("      Nothing installed.")
            sys.exit(0)
    og_home = c.expand(args.og_home) if args.og_home else dest
    for sub in ("og-models", "og-state", "og-runs"):
        (og_home / sub).mkdir(parents=True, exist_ok=True)
    c.ok(f"workspace: {dest}")
    record("preflight", "OK", dest)
    return dest, og_home.resolve()


def step_muiogo_ai(dest):
    CURRENT[0] = "muiogo-ai"
    step(1, "MUIOGO-AI (client + skills)")
    ai_dir = THIS_REPO if (THIS_REPO / "client" / "pyproject.toml").is_file() else None
    if ai_dir:
        c.ok(f"running from checkout: {ai_dir}")
    uv = c.find_uv()
    if not uv:
        c.detail("  installing uv (https://astral.sh/uv), which manages every environment here")
        if c.WINDOWS:
            c.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                   "irm https://astral.sh/uv/install.ps1 | iex"], check=False, capture=True)
        else:
            c.run(["sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"], check=False, capture=True)
        uv = c.find_uv()
        if not uv:
            die("could not install uv; install it from https://docs.astral.sh/uv/ and run this again")
    runtime = dest / "MUIOGO-AI"
    if ai_dir and runtime.exists() and c.same_dir(ai_dir, runtime):
        runtime = ai_dir
        c.skip("runtime copy (the installer already runs from it)")
    elif (runtime / ".git").is_dir():
        if ai_dir and (ai_dir / ".git").exists():
            r = c.run(["git", "-C", runtime, "pull", "--ff-only", "--quiet", ai_dir], check=False, capture=True)
            if r.returncode != 0:
                c.warn(f"could not update {runtime} from {ai_dir}", "continuing with what is there")
        c.skip("runtime copy")
    else:
        source = str(ai_dir) if ai_dir and (ai_dir / ".git").exists() else MUIOGO_AI_REPO
        r = c.run(["git", "clone", "--quiet", source, runtime], check=False, capture=True)
        if r.returncode != 0:
            die(f"could not copy MUIOGO-AI into {runtime}: {r.stderr.strip()}")
        if source != MUIOGO_AI_REPO:
            c.run(["git", "-C", runtime, "remote", "set-url", "origin", MUIOGO_AI_REPO], check=False, capture=True)
            dirty = c.run(["git", "-C", ai_dir, "status", "--porcelain"], check=False, capture=True).stdout.strip()
            if dirty:
                c.warn("your checkout has uncommitted changes", "they are not part of the runtime copy")
        c.ok(f"runtime copy: {runtime}")
    ai_dir = ai_dir or runtime
    r = c.run([uv, "sync", "-q"], cwd=runtime / "client", env=c.clean_env(), check=False, capture=True)
    if r.returncode != 0:
        die(f"could not set up the client environment in {runtime / 'client'}:\n{r.stderr.strip()[-800:]}")
    muiogo = c.venv_command(runtime / "client", "muiogo")
    if not muiogo:
        die(f"the client environment has no muiogo command ({runtime / 'client' / '.venv'})")
    c.ok(f"client ready ({muiogo})")
    record("muiogo-ai", "OK", runtime)
    return uv, ai_dir, runtime, muiogo


_CATALOG: dict = {}


def _catalog_copy():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") if c.WINDOWS else Path.home() / ".cache"
    return base / "muiogo-ai" / "og-catalog.json"


def og_catalog():
    """OG-Core's catalogue of country models, {key: entry}; read once. A copy is kept, so a
    repair without internet still knows the models."""
    if not _CATALOG:
        copy = _catalog_copy()
        try:
            text = c.fetch_text(OG_CATALOG)
            repos = json.loads(text)["repos"]
            try:
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_text(text, encoding="utf-8")
            except OSError:
                pass
        except (RuntimeError, ValueError, KeyError) as e:
            try:
                repos = json.loads(copy.read_text(encoding="utf-8"))["repos"]
                c.detail(f"  OG-Core's list of country models could not be read ({e}); using the saved copy")
            except (OSError, ValueError, KeyError):
                die(f"could not read OG-Core's list of country models (is the internet reachable?): {e}")
        _CATALOG.update({r["key"]: r for r in repos})
    return _CATALOG


def _has_multi_industry(entry):
    """Does the country's OG repository ship a multi-industry parameter file? None if unknown."""
    url = f"https://api.github.com/repos/{entry['owner']}/{entry['repo']}/contents/{entry['package']}"
    try:
        listing = json.loads(c.fetch_text(url, attempts=2))
    except (RuntimeError, ValueError):
        return None
    names = [x.get("name", "") for x in listing if isinstance(x, dict)]
    return any(n.endswith(".json") and ("multi" in n.lower()) for n in names)


def country_table(ai_dir):
    """Every country these models cover, with what exists for it, as printable lines."""
    catalog = og_catalog()
    clews_dir = ai_dir / "clews" / "countries"
    isos = {k[3:].upper() for k in catalog if k != "og-core"} | {p.stem.upper() for p in clews_dir.glob("*.json")}
    rows = []
    for iso in sorted(isos):
        entry = catalog.get(f"og-{iso.lower()}")
        has_clews = (clews_dir / f"{iso}.json").is_file()
        name = country_names(ai_dir, [f"og-{iso.lower()}" if entry else f"clews-{iso.lower()}"])
        if entry and has_clews:
            multi = _has_multi_industry(entry)
            couple = ("yes" if multi else "no: economy model has one industry" if multi is False
                      else "check after install")
        elif entry:
            couple = "no: no energy model yet"
        else:
            couple = "no: no economy model yet"
        rows.append((name, iso, "yes" if entry else "-", "yes" if has_clews else "-", couple))
    head = ("Country", "Code", "Economy model (OG)", "Energy model (CLEWs)", "Can be coupled")
    widths = [max(len(r[i]) for r in rows + [head]) for i in range(5)]
    fmt = "  " + "   ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*head).rstrip()] + [fmt.format(*r).rstrip() for r in rows]
    lines.append("")
    lines.append("  Install with --country and the code, e.g. --country PHL or --country PHL,ETH. Coupling needs")
    lines.append("  both models, and an economy model with electricity as its own industry (checked again when")
    lines.append("  you run the link).")
    return lines


_COUNTRIES: list = []


def resolve_countries(args, ai_dir):
    """--country installs whatever exists for each country: its OG economy model (from OG-Core's
    catalogue) and its CLEWs energy model (from MUIOGO-AI's list of published cases). Coupling
    needs both, but either one alone is useful; a country with neither is an error."""
    og_keys = [k.strip() for k in (args.og or "").split(",") if k.strip() and k.strip() != "none"]
    clews_keys = [k.strip() for k in (args.clews or "").split(",") if k.strip()]
    if _COUNTRIES:
        return _COUNTRIES[0]
    isos = [x.strip().upper() for x in (args.country or "").split(",") if x.strip()]
    if isos:
        catalog = og_catalog()
        clews_dir = ai_dir / "clews" / "countries"
        for iso in isos:
            og_key = f"og-{iso.lower()}"
            has_og = og_key in catalog
            has_clews = (clews_dir / f"{iso}.json").is_file()
            if not (has_og or has_clews):
                raise BadInput(f"'{iso}' is not a country these models cover yet. These are:\n\n"
                               + "\n".join(country_table(ai_dir)))
            name = country_names(ai_dir, [og_key if has_og else f"clews-{iso.lower()}"])
            if has_og:
                og_keys.append(og_key)
            else:
                c.warn(f"{name}: no OG economy model is published yet", "installing its energy model only")
            if has_clews:
                clews_keys.append(f"clews-{iso.lower()}")
            else:
                c.warn(f"{name}: no CLEWs energy model is published here yet", "installing its economy model only")
        c.ok(f"countries: OG {', '.join(og_keys) or 'none'}; CLEWs {', '.join(clews_keys) or 'none'}")
    _COUNTRIES.append((list(dict.fromkeys(og_keys)), list(dict.fromkeys(clews_keys))))
    return _COUNTRIES[0]


def follow_pin(name, repo_dir, pin, fresh, after=None):
    """Bring a component the installation owns to its tested version (`pin`), on every run.

    Moved only when it has no changes or commits of its own and is on the version the installer
    left it at (detached at a tested commit, or the default branch a first clone lands on): a
    component someone switched to another branch, edited or committed to is kept, with a note. A fetch that
    fails (no internet) keeps the current version on a repair, and stops a first install.
    `after` runs once the version moved (e.g. re-syncing its environment). Returns the summary
    word, or None when nothing changed."""
    cur = c.git_ref(repo_dir) or "?"
    if cur.startswith(pin[:8]) or pin.startswith(cur):
        c.ok(f"{name} at the tested version {pin[:8]}")
        return None
    def git(*a):
        return c.run(["git", "-C", repo_dir, *a], check=False, capture=True)
    branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    dirty = git("status", "--porcelain", "--untracked-files=no").stdout.strip()
    fetched = git("fetch", "--quiet", "origin")
    own_commits = False
    if fetched.returncode == 0 and not dirty:
        if branch == "HEAD":        # detached: its commit should be on some branch of origin
            own_commits = not git("branch", "-r", "--contains", "HEAD").stdout.strip()
        elif branch in ("main", "master"):
            ahead = git("rev-list", "--count", f"origin/{branch}..HEAD").stdout.strip()
            own_commits = ahead not in ("", "0")
    if dirty or own_commits or branch not in ("HEAD", "main", "master"):
        why = ("has changes of its own" if dirty else "has commits of its own" if own_commits
               else f"was switched to the branch '{branch}'")
        c.warn(f"{name} {why}; kept at {cur}, not moved to the tested version {pin[:8]}")
        record(f"version: {name}", "SKIP", f"kept {cur}")
        return "kept your version"
    moved = c.run(["git", "-C", repo_dir, "checkout", "--quiet", "--detach", pin], check=False, capture=True)
    if moved.returncode != 0:
        reason = (moved.stderr or fetched.stderr or "").strip().splitlines()[-1:] or ["unknown"]
        if fresh:
            die(f"could not move {name} to the tested version {pin[:8]}: {reason[0]}")
        c.warn(f"could not update {name} to the tested version {pin[:8]} ({reason[0]})", "kept the current one")
        return "kept the current version (could not update)"
    if after:
        after()
    c.ok(f"{name} moved to the tested version {pin[:8]}")
    return "updated to the tested version"


def _component_command(script, ps_args, sh_args):
    """How to run a component's own installer on this system."""
    if c.WINDOWS:
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script, *ps_args]
    return ["bash", script, *sh_args]


def step_muiogo(args, dest, og_home, ai_dir, uv):
    CURRENT[0] = "muiogo"
    step(2, "MUIOGO (its own installer: app, solvers, demo data)")
    muiogo_dir = dest / "MUIOGO"
    was_here = c.venv_python(muiogo_dir) is not None and (muiogo_dir / "API" / "app.py").is_file()
    if was_here:
        c.skip("MUIOGO install")
        record("muiogo", "SKIP", muiogo_dir)
        SUMMARY["muiogo"] = "already installed"
    else:
        tmp = Path(tempfile.mkdtemp(prefix="muiogo-ai-"))
        CLEANUP.append(tmp)
        pin_path = ai_dir / "scripts" / "MUIOGO_PIN"
        url = MUIOGO_INSTALLER
        if pin_path.is_file():          # the installer of the tested version, not today's
            url = url.replace("/main/", "/" + pin_path.read_text().strip() + "/")
        script = c.download(url, tmp / Path(url).name)
        env = c.clean_env({"PORT": args.port})
        if not c.WINDOWS:
            # MUIOGO's installer opens a browser when it finishes; these no-op stand-ins for
            # `open` and `xdg-open` keep it closed. Its auto-start is our sign that it worked.
            shim = tmp / "shim"
            shim.mkdir()
            for name in ("open", "xdg-open"):
                (shim / name).write_text("#!/bin/sh\nexit 0\n")
                (shim / name).chmod(0o755)
            env["PATH"] = f"{shim}{os.pathsep}{env.get('PATH', '')}"
        else:
            c.detail("  MUIOGO's own installer may open a browser tab when it finishes; it can be closed.")
        cmd = _component_command(script, ["-Dest", dest, "-Yes"] + (["-NoDemoData"] if args.no_demo_data else []),
                                 ["--dest", dest, "--yes"] + (["--no-demo-data"] if args.no_demo_data else []))
        log = dest / "muiogo-install.log"
        c.detail(f"  installing (log: {log}); this takes a few minutes the first time")
        proc = c.spawn(cmd, env=env, log=log)
        SERVER.append(proc)             # stopped on Ctrl+C or any failure, not left running
        deadline = time.time() + 900
        up = False
        while time.time() < deadline:
            if c.port_open(args.port):
                up = True
                break
            if proc.poll() is not None:
                break
            time.sleep(2)
        c.stop_tree(proc.pid)       # the app it auto-started, and anything else it left running
        SERVER.remove(proc)
        if not up:
            if proc.poll() is not None:
                die(f"MUIOGO's installer stopped without starting the app; see {log}")
            die(f"MUIOGO did not answer on port {args.port} within 15 minutes; see {log}")
        c.ok(f"MUIOGO installed; it answered on port {args.port}")
        record("muiogo", "OK", muiogo_dir)
        SUMMARY["muiogo"] = "installed"

    pin_file = ai_dir / "scripts" / "MUIOGO_PIN"
    if pin_file.is_file():
        def resync():
            r = c.run([uv, "sync", "-q"], cwd=muiogo_dir, env=c.clean_env(), check=False, capture=True)
            if r.returncode != 0:
                die(f"could not update MUIOGO's environment:\n{r.stderr.strip()[-800:]}")
        word = follow_pin("MUIOGO", muiogo_dir, pin_file.read_text().strip(), fresh=not was_here, after=resync)
        if word and was_here:
            SUMMARY["muiogo"] = word
        if was_here and word != "updated to the tested version":
            resync()                    # repairs an environment a failed or interrupted run left behind

    # This installation's OG registry goes into MUIOGO's own .env, which MUIOGO reads however
    # it is started, so it never shares (and displaces) the registry of another MUIOGO on the
    # machine. Re-run every time; a key someone set to another value is left alone.
    env_file = muiogo_dir / ".env"
    text = env_file.read_text(encoding="utf-8") if env_file.is_file() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    env_ok = True
    for key, want in (("MUIOGO_OG_DATA_DIR", og_home / "og-state"), ("MUIOGO_OG_MODELS_DIR", og_home / "og-models")):
        have = next((ln.split("=", 1)[1].strip() for ln in text.splitlines() if ln.startswith(f"{key}=")), None)
        if have is None:
            text += f"{key}={want}\n"
        elif not (Path(have).exists() and c.same_dir(have, want)):
            c.warn(f"{key} in {env_file} points at {have}, not {want}; leaving it alone")
            env_ok = False
    env_file.write_text(text, encoding="utf-8")
    if env_ok:
        c.ok(f"OG registry kept inside this installation ({og_home / 'og-state'})")
        record("og-registry", "OK", og_home / "og-state")
    else:
        record("og-registry", "FAIL", "an existing .env points elsewhere")
    for solver in ("glpsol", "cbc"):
        if not shutil.which(solver):
            c.detail(f"  note: '{solver}' is not on PATH; MUIOGO uses the copy its installer set up")
    return muiogo_dir


def step_og(args, dest, og_home, og_keys):
    CURRENT[0] = "og-models"
    installed = []
    if not og_keys:
        step(3, "OG model(s): none requested (add them with --country or --og)")
        record("og-models", "SKIP", "none requested")
        SUMMARY["og"] = "none chosen"
        return installed
    step(3, f"OG model(s): {', '.join(og_keys)} (OG-Core's own installer)")
    _script = []

    def og_installer():             # fetched only when a model needs installing
        if not _script:
            tmp = Path(tempfile.mkdtemp(prefix="og-install-"))
            CLEANUP.append(tmp)
            _script.append(c.download(OG_INSTALLER, tmp / Path(OG_INSTALLER).name))
        return _script[0]
    catalog = og_catalog()
    for key in og_keys:
        if key == "og-core":
            c.skip("og-core", "a dependency of every country model, not something to run")
            continue
        entry = catalog.get(key)
        if entry is None:
            if args.update:
                c.warn(f"{key} is installed but not in the catalogue", "not updating it")
                record(f"update-{key}", "SKIP", "not in catalogue")
                continue
            die(f"'{key}' is not in OG-Core's catalogue of country models")
        repo, pkg = entry["repo"], entry["package"]
        model_dir = og_home / "og-models" / repo
        import_name = pkg.replace("-", "_")
        if args.update and (model_dir / ".git").is_dir():
            update_model(key, model_dir, dest)
        py = c.venv_python(model_dir)
        imports = py is not None and c.run([py, "-c", f"import {import_name}"], check=False, capture=True).returncode == 0
        if imports:
            c.skip(f"{key} ({model_dir})")
            SUMMARY.setdefault("og", "already installed")
        else:
            SUMMARY["og"] = "installed"
            if model_dir.exists():
                c.warn(f"{key} is present but does not import yet", "finishing the install")
            log = dest / f"og-install-{key}.log"
            c.detail(f"  installing {key} into {model_dir}; a full model environment takes several minutes")
            cmd = _component_command(og_installer(), ["-Repo", key, "-Dest", og_home / "og-models", "-Yes", "-NoLog"],
                                     ["--repo", key, "--dest", og_home / "og-models", "--yes", "--no-log"])
            r = c.run(cmd, env=c.clean_env(), log=log, check=False)
            py = c.venv_python(model_dir)
            if r.returncode != 0:
                # OG-Core's Windows installer ends with an import check that Windows PowerShell 5.1
                # fails on ANY line Python writes to stderr, harmless ones included (matplotlib's
                # "building the font cache" on a machine's first import). That check is its last
                # step, so a model that imports here is fully installed.
                imports_now = py is not None and c.run([py, "-c", f"import {import_name}"],
                                                       check=False, capture=True).returncode == 0
                if not imports_now:
                    die(f"OG-Core's installer failed for {key}; see {log}")
                c.detail(f"  note: OG-Core's installer reported a problem for {key}, but the model imports; "
                         "this is the known harmless stderr message on Windows (see the log)")
        if py is None or c.run([py, "-c", f"import {import_name}"], check=False, capture=True).returncode != 0:
            c.warn(f"{key} still does not import after a full install")
            c.note(f"Log: {dest / f'og-install-{key}.log'}")
            c.note(f"Move {model_dir} aside (do not delete it) and run this installer again.")
            die(f"{key} is not usable")
        c.ok(f"{key} works in its own environment")
        keep_install_record(key, model_dir, dest / f"og-install-{key}.log")
        installed.append({"key": key, "repo": repo, "package": pkg, "name": entry.get("description", repo),
                          "path": model_dir})
    record("og-models", "OK", f"{', '.join(m['key'] for m in installed)} -> {og_home / 'og-models'}")
    return installed


def keep_install_record(key, model_dir, log):
    """OG-Core's installer normally leaves its log, `.install-<time>.log`, beside the model; the
    og-run skill's check before a run reads it to confirm the copy was installer-made. Ours ran
    with --no-log and its output went to our own log, so keep a copy under the installer's name."""
    record_file = model_dir.parent / f".install-{key}.log"
    if record_file.is_file() or not log.is_file():
        return
    text = log.read_text(encoding="utf-8", errors="replace")
    if "installed successfully" in text:
        try:
            record_file.write_text(text, encoding="utf-8")
        except OSError:
            pass


def update_model(key, model_dir, dest):
    """--update: fast-forward a clean clone on a tracking branch and re-sync its environment."""
    log = dest / f"og-update-{key}.log"
    dirty = c.run(["git", "-C", model_dir, "status", "--porcelain", "--untracked-files=no"],
                  check=False, capture=True).stdout.strip()
    if dirty:
        c.warn(f"{key} has local changes in {model_dir}", "not updating it")
        record(f"update-{key}", "SKIP", "local changes")
        return
    if c.run(["git", "-C", model_dir, "rev-parse", "--abbrev-ref", "@{u}"], check=False, capture=True).returncode:
        c.warn(f"{key} is not on a branch that tracks its remote", "not updating it")
        record(f"update-{key}", "SKIP", "no tracking branch")
        return
    before = c.git_ref(model_dir)
    if c.run(["git", "-C", model_dir, "pull", "--ff-only", "--quiet"], log=log, check=False).returncode:
        c.warn(f"{key}: git pull failed", f"see {log}")
        record(f"update-{key}", "FAIL", "git pull")
        return
    after = c.git_ref(model_dir)
    if before == after:
        c.ok(f"{key} already at the latest version ({after})")
        record(f"update-{key}", "OK", f"already current ({after})")
        return
    c.detail(f"  {key}: {before} -> {after}, updating its environment (a few minutes)")
    r = c.run([c.find_uv() or "uv", "sync", "--extra", "dev"], cwd=model_dir, env=c.clean_env(), log=log, check=False)
    if r.returncode == 0:
        c.ok(f"{key} updated {before} -> {after}")
        record(f"update-{key}", "OK", f"{before} -> {after}")
    else:
        c.warn(f"{key}: updating its environment failed", f"see {log}")
        record(f"update-{key}", "FAIL", "uv sync")


def step_link(args, dest, og_home, models):
    CURRENT[0] = "ogclews-link"
    if args.no_link:
        step(4, "the OG-CLEWS link: skipped (--no-link)")
        record("ogclews-link", "SKIP", "--no-link")
        SUMMARY["link"] = "skipped (--no-link)"
        return None
    step(4, "the OG-CLEWS link (its own setup)")
    link_dir = dest / "ogclews-link"
    if (link_dir / ".git").is_dir():
        c.skip("clone")
    else:
        r = c.run(["git", "clone", "--quiet", LINK_REPO, link_dir], check=False, capture=True)
        if r.returncode != 0:
            die(f"could not download the OG-CLEWS link: {r.stderr.strip()}")
    link_word = None
    pin_file = THIS_REPO / "scripts" / "LINK_PIN"
    if pin_file.is_file():
        link_word = follow_pin("the link", link_dir, pin_file.read_text().strip(),
                               fresh=not (link_dir / ".venv").is_dir())
    log = dest / "link-setup.log"
    setup = [sys.executable, link_dir / "scripts" / "setup.py"]
    if c.run(setup, cwd=link_dir, env=c.clean_env(), log=log, check=False).returncode:
        die(f"the link's setup failed; see {log}")
    c.ok("link environment ready")
    for m in models:
        r = c.run(setup + ["--og-path", m["path"], "--key", m["key"]], cwd=link_dir, env=c.clean_env(),
                  log=log, check=False)
        if r.returncode:
            die(f"registering {m['key']} with the link failed; see {log}")
        c.ok(f"{m['key']} registered with the link")
    record("ogclews-link", "OK", link_dir)
    SUMMARY["link"] = (link_word or "ready") + (", connected to " + ", ".join(m["key"].upper() for m in models)
                                                if models else "")
    return link_dir


def start_server(muiogo_dir, og_home, port, dest):
    py = c.venv_python(muiogo_dir)
    env = c.clean_env({"MUIOGO_OG_MODELS_DIR": og_home / "og-models",
                       "MUIOGO_OG_DATA_DIR": og_home / "og-state", "PORT": port})
    proc = c.spawn([py, muiogo_dir / "API" / "app.py"], cwd=muiogo_dir, env=env, log=dest / "muiogo-server.log")
    SERVER.append(proc)
    deadline = time.time() + 90
    while time.time() < deadline:
        if c.http_json(f"http://127.0.0.1:{port}/getCases", timeout=5) is not None:
            return proc
        if proc.poll() is not None:
            break
        time.sleep(2)
    die(f"MUIOGO did not start for the checks; see {dest / 'muiogo-server.log'}")


def case_names(port):
    reply = c.http_json(f"http://127.0.0.1:{port}/getCases", timeout=30)
    return json.dumps(reply) if reply is not None else ""


def install_clews(args, dest, ai_dir, clews_keys):
    """Each country's ONE curated case (clews/countries/<ISO3>.json), downloaded, checksum-verified
    and uploaded to MUIOGO. Only this path runs: MUIOGO's own /clews install layer picks a
    different case from the country repository (its newest), so running both left two cases for
    one country."""
    installed = []
    repos = {r["key"]: r for r in json.loads((ai_dir / "clews" / "clews-repos.json").read_text())["repos"]}
    for key in clews_keys:
        CURRENT[0] = key
        if key not in repos:
            die(f"CLEWs key '{key}' is not in clews/clews-repos.json")
        iso = repos[key]["iso3"]
        manifest = ai_dir / "clews" / "countries" / f"{iso}.json"
        if not manifest.is_file():
            die(f"missing CLEWs manifest: {manifest}")
        m = json.loads(manifest.read_text())
        cases = m["cases"]
        if args.case:
            pick = [x for x in cases if x["case"] == args.case]
            if not pick:
                die(f"case {args.case} is not in the manifest for {iso}")
        else:
            pick = [x for x in cases if x.get("recommended")] or cases[:1]
        case, archive = pick[0]["case"], pick[0]["archive"]
        if f'"{case}"' in case_names(args.port):
            c.skip(case)
            installed.append((key, case))
            record(key, "SKIP", case)
            SUMMARY.setdefault("clews", "already installed")
            continue
        src = m["source"]
        base = f"https://raw.githubusercontent.com/{src['owner']}/{src['repo']}/{src['ref']}/{src['dir']}"
        c.detail(f"  downloading {archive} from {src['owner']}/{src['repo']}")
        zpath = c.download(f"{base}/{archive}", dest / archive)
        sums = None
        if src.get("sha256sums"):
            sums = c.download(f"{base}/{src['sha256sums']}", dest / f"{archive}.sums")
            want = None
            for line in sums.read_text().splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[-1].lstrip("*./") == archive:
                    want = parts[0]
            if want is None:
                die(f"{archive} is not listed in the checksum file")
            digest = hashlib.sha256()
            with open(zpath, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
            if digest.hexdigest() != want:
                die(f"the download of {archive} is damaged (checksum mismatch); run this again")
            c.ok("checksum verified")
        reply = c.http_upload(f"http://127.0.0.1:{args.port}/uploadCase", zpath)
        (dest / f"upload-{key}.log").write_text(reply or "", encoding="utf-8")
        if f'"{case}"' not in case_names(args.port):
            die(f"case {case} is not in MUIOGO after the upload; see {dest / f'upload-{key}.log'}")
        zpath.unlink(missing_ok=True)
        if sums:
            sums.unlink(missing_ok=True)
        c.ok(f"case installed in MUIOGO: {case}")
        installed.append((key, case))
        record(key, "OK", case)
        SUMMARY["clews"] = "installed"
    return installed


def register_og(args, og_home, models):
    for m in models:
        cid = m["repo"].rsplit("-", 1)[-1].upper()
        reply = c.http_json(f"http://127.0.0.1:{args.port}/ogc/registerLocalCalibration", {
            "country_id": cid, "country_name": m["name"], "local_path": str(m["path"]),
            "package_name": m["package"], "run_uv_sync": False})
        install_id = (reply or {}).get("install_id") if isinstance(reply, dict) else None
        if not install_id:
            c.warn(f"MUIOGO did not accept {m['key']}: {reply}")
            record(f"register-{m['key']}", "FAIL", reply)
            continue
        state = "pending"
        for _ in range(60):
            status = c.http_json(f"http://127.0.0.1:{args.port}/ogc/getInstallStatus?install_id={install_id}") or {}
            state = status.get("install_state", "") if isinstance(status, dict) else ""
            if state in ("installed", "failed"):
                break
            time.sleep(2)
        if state == "installed":
            c.ok(f"MUIOGO knows {m['key']}")
            record(f"register-{m['key']}", "OK", cid)
        else:
            c.warn(f"MUIOGO registration of {m['key']}: {state}")
            record(f"register-{m['key']}", "FAIL", f"state={state}")


def verify(args, dest, og_home, muiogo_dir, link_dir, models):
    CURRENT[0] = "verify"
    cases = case_names(args.port)
    if '"CLEWs Demo"' in cases:
        c.ok("MUIOGO answers; its demo case is there")
        c.http_json(f"http://127.0.0.1:{args.port}/generateDataFile",
                    {"casename": "CLEWs Demo", "caserunname": "REF"}, timeout=60)
        reply = c.http_json(f"http://127.0.0.1:{args.port}/run",
                            {"casename": "CLEWs Demo", "caserunname": "REF", "solver": "cbc"}, timeout=570)
        if isinstance(reply, dict) and reply.get("status_code") == "success":
            c.ok("the demo case solves with CBC")
        else:
            die(f"the demo case did not solve: {reply}")
    elif args.no_demo_data:
        c.warn("no demo case", "--no-demo-data")
    else:
        die("MUIOGO's demo case is missing")
    if link_dir:
        r = c.run([sys.executable, link_dir / "scripts" / "setup.py", "--check"], cwd=link_dir,
                  env=c.clean_env(), check=False, capture=True)
        if r.returncode:
            die("the link's own check failed:\n" + (r.stdout + r.stderr).strip()[-800:])
        c.ok("the link's own check passes")
    env_text = (muiogo_dir / ".env").read_text(encoding="utf-8") if (muiogo_dir / ".env").is_file() else ""
    active = next((ln.split("=", 1)[1].strip() for ln in env_text.splitlines()
                   if ln.startswith("MUIOGO_OG_DATA_DIR=")), "")
    if not (active and Path(active).exists() and c.same_dir(active, og_home / "og-state")):
        die(f"this MUIOGO reads the OG registry at '{active or 'unset'}', not {og_home / 'og-state'}")
    c.ok(f"self-contained: the OG registry is {og_home / 'og-state'}")
    if models:
        if not (og_home / "og-state" / "og_calibrations_installed.json").is_file():
            die("the OG models were registered, but not in this installation's registry")
        c.ok("registrations landed in this installation's registry")
    what = "demo solve + self-containment" + (" + OG imports" if models else "") + (" + link check" if link_dir else "")
    record("verify", "OK", what)


def write_manifest(dest, og_home, muiogo_dir, runtime, link_dir, models, clews_cases, port):
    CURRENT[0] = "manifest"
    def ver(cmd, *flags):
        exe = shutil.which(cmd)
        if not exe:
            return None
        r = c.run([exe, *flags], check=False, capture=True)
        out = (r.stdout or r.stderr or "").strip().splitlines()
        return out[0].strip() if out else exe
    og = [{"key": m["key"], "repo": m["repo"], "package": m["package"], "path": str(m["path"]),
           "ref": c.git_ref(m["path"]), "python": str(c.venv_python_path(m["path"]))} for m in models]
    seen = {m["key"] for m in og}
    for path in sorted(glob.glob(str(og_home / "og-models" / "*"))):       # what is on disk, too
        key = "og-" + Path(path).name.rsplit("-", 1)[-1].lower()
        if key not in seen and (Path(path) / ".venv").is_dir():
            og.append({"key": key, "repo": Path(path).name, "package": None, "path": path,
                       "ref": c.git_ref(path), "python": str(c.venv_python_path(path))})
    cases = [{"key": k, "case": case} for k, case in clews_cases]
    known = {x["case"] for x in cases}
    for path in sorted(glob.glob(str(muiogo_dir / "WebAPP" / "DataStorage" / "*"))):
        if Path(path).name not in known and (Path(path) / "genData.json").is_file():
            cases.append({"key": None, "case": Path(path).name})
    manifest = {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "workspace": str(dest), "kind": "installed", "adopted": False,
        "platform": sys.platform,
        "muiogo": {"path": str(muiogo_dir), "ref": c.git_ref(muiogo_dir),
                   "python": str(c.venv_python_path(muiogo_dir)),
                   "url": f"http://127.0.0.1:{port}", "port": int(port),
                   "og_models_dir": str(og_home / "og-models"), "og_state_dir": str(og_home / "og-state")},
        "muiogo_ai": {"path": str(runtime), "ref": c.git_ref(runtime),
                      "client_python": str(c.venv_python_path(runtime / "client"))},
        "ogclews_link": {"path": str(link_dir) if link_dir else None, "ref": c.git_ref(link_dir),
                         "python": str(c.venv_python_path(link_dir)) if link_dir else None},
        "og_models": og,
        "clews_cases": cases,
        "solvers": {"glpsol": ver("glpsol", "--version"), "cbc": shutil.which("cbc")},
    }
    out = dest / "manifest.json"
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    c.ok(f"manifest: {out}")
    record("manifest", "OK", out)
    return out


def add_to_user_path_windows(directory):
    """Put `directory` on the user's PATH for new terminals, keeping the variable's registry type
    (REG_EXPAND_SZ entries such as %USERPROFILE% must keep expanding). True if it is there now."""
    try:
        import ctypes
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                value, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                value, kind = "", winreg.REG_EXPAND_SZ
            parts = [p for p in value.split(";") if p]
            if any(os.path.normcase(os.path.expandvars(p)).rstrip("\\") ==
                   os.path.normcase(str(directory)).rstrip("\\") for p in parts):
                return True
            winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts + [str(directory)]))
        # tell running programs (Explorer, new terminals) that the environment changed
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None)
        return True
    except Exception:  # noqa: BLE001 -- reported to the user with the manual step
        return False


def add_to_shell_profile(directory):
    """Put `directory` on PATH for new macOS/Linux terminals, as uv's own installer does: one
    line in the startup file of the user's shell. The file it changed, or None."""
    shell = Path(os.environ.get("SHELL", "")).name
    home = Path.home()
    if shell == "zsh":
        profile = home / ".zshrc"
    elif shell == "bash":
        profile = home / (".bash_profile" if sys.platform == "darwin" else ".bashrc")
    else:
        return None
    line = 'export PATH="$HOME/.local/bin:$PATH"  # added by the MUIOGO-AI installer'
    try:
        text = profile.read_text(encoding="utf-8") if profile.exists() else ""
        def sets_path(ln):
            ln = ln.strip()
            return (not ln.startswith("#") and ".local/bin" in ln
                    and ("PATH" in ln or ln.endswith(".local/bin/env") or ln.endswith('.local/bin/env"')))
        if any(sets_path(ln) for ln in text.splitlines()):
            return profile       # already set up there (uv's own line counts): leave it alone
        with open(profile, "a", encoding="utf-8") as fh:
            fh.write(("" if not text or text.endswith("\n") else "\n") + line + "\n")
        return profile
    except OSError:
        return None


def write_launcher(dest, og_home, runtime_muiogo, manifest, port):
    CURRENT[0] = "launcher"
    r = c.run([runtime_muiogo, "launcher", manifest, "--out", LAUNCHER, "--state-home", og_home],
              env=c.clean_env(), check=False, capture=True)
    if r.returncode != 0 or not LAUNCHER.exists():
        c.warn("could not write the muiogo-ai command")
        c.note("Until that is fixed, use this installation's client directly:")
        c.show_cmd(f"{runtime_muiogo} --url http://127.0.0.1:{port}")
        record("launcher", "FAIL", "see above")
        return
    c.ok(f"muiogo-ai command written ({LAUNCHER})")
    if not c.on_path(LAUNCHER.parent, os.environ.get("MUIOGO_AI_USER_PATH")):
        profile = None if c.WINDOWS else add_to_shell_profile(LAUNCHER.parent)
        if c.WINDOWS and add_to_user_path_windows(LAUNCHER.parent):
            c.ok(f"added {LAUNCHER.parent} to your PATH", "open a new terminal for it to take effect")
        elif profile:
            c.ok(f"{LAUNCHER.parent} is on your PATH through {profile}", "new terminals find muiogo-ai")
        else:
            c.warn(f"{LAUNCHER.parent} is not on your PATH")
            if c.WINDOWS:
                c.note(f"Add it in Settings > System > About > Advanced system settings > Environment Variables,")
                c.note(f"or run the command by its full path: {LAUNCHER}")
            else:
                c.note("Add this line to your shell's startup file (~/.zshrc on macOS, ~/.bashrc on Linux):")
                c.show_cmd('export PATH="$HOME/.local/bin:$PATH"')
    record("launcher", "OK", LAUNCHER)


def offer_skills(args, ai_dir):
    skills = [p for p in (ai_dir / ".agents" / "skills").glob("*") if p.is_dir()]
    if args.no_skills or not skills:
        return
    print()
    print(f"  {c.BOLD}Modelling skills{c.RESET}")
    print(f"  {len(skills)} skills teach an AI assistant how to build, calibrate, run and review these models.")
    print("  They are ALREADY ACTIVE inside this repository: open it in Claude Code or Codex and they load")
    print("  by themselves. Saying yes below only adds a copy for your OTHER projects.")
    extra = (["--tool", args.skills_tool] if args.skills_tool else []) + (["--yes"] if args.yes else [])
    if args.yes and not args.skills_tool:
        c.skip("skills for other projects", "no --skills-tool given")
        decided = False
    elif c.prompt_yn("Also install a copy for your other projects?", False, args.yes):
        r = c.run([sys.executable, ai_dir / "scripts" / "install_skills.py", *extra], check=False)
        if r.returncode:
            print("  The skills installer did not finish; run it again when convenient.")
        decided = True
    else:
        decided = False
    if not decided:
        print("  Kept in the repository only; they work whenever you open it there.")
        launcher = "install-skills.ps1" if c.WINDOWS else "install-skills.sh"
        print(f"  To add them to your other projects later: {ai_dir / 'scripts' / launcher}")


# ── main ──────────────────────────────────────────────────────────────────────


def parse(argv):
    launcher = (r"powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1" if c.WINDOWS
                else "./scripts/install.sh")
    ap = argparse.ArgumentParser(
        prog=launcher, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Install MUIOGO-AI: MUIOGO, OG country models and the OG-CLEWS link, then check it all works.",
        epilog=f"""examples:
  {launcher}                                          MUIOGO, solvers and demo data
  {launcher} --country PHL                            plus the Philippines' economy (OG) and energy (CLEWs) models
  {launcher} --country PHL,ETH                        ...and Ethiopia's economy model (it has no CLEWs model yet)
  {launcher} --country PHL --yes --skills-tool claude hands-free, skills installed
  {launcher} --og og-zaf,og-idn --no-link             two OG models, no link
  {launcher} --update                                 update the installed OG models""")
    ap.add_argument("--dest", help="where the installation lives (asked if not given; default ~/muiogoai)")
    ap.add_argument("--country", help="countries to set up, comma-separated (e.g. PHL,ETH): each one's OG economy model "
                                      "and CLEWs energy model, whichever exist")
    ap.add_argument("--list", action="store_true",
                    help="show the countries these models cover, and which can be coupled; install nothing")
    ap.add_argument("--og", help="OG models only (og-phl,og-eth,...); 'none' for none")
    ap.add_argument("--clews", help="CLEWs countries only (clews-phl,...)")
    ap.add_argument("--case", help="a specific CLEWs case instead of the recommended one")
    ap.add_argument("--og-home", help="where OG models and their registry live (default: inside --dest)")
    ap.add_argument("--update", action="store_true", help="update every OG model installed here to its latest version")
    ap.add_argument("--no-link", action="store_true", help="skip the OG-CLEWS link")
    ap.add_argument("--no-demo-data", action="store_true", help="don't install MUIOGO's demo data")
    ap.add_argument("--no-verify", action="store_true", help="skip the final checks (discouraged)")
    ap.add_argument("--no-skills", action="store_true", help="don't offer to install the skills at the end")
    ap.add_argument("--skills-tool", choices=["claude", "codex", "both"], help="assistant for the skills")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="answer yes to every question except the install folder (give --dest for that)")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="show every detail of each step and its PASS/FAIL (always written to install.log)")
    ap.add_argument("--port", type=int, default=None,
                    help=f"port for this installation (default {DEFAULT_PORT}; a repair keeps the one it has)")
    return ap.parse_args(argv)


def _uninstall_hint(dest, ai_dir):
    """The uninstall command with its full path, so it works from any folder (the closing message
    says to run it from the home folder: Windows cannot move a folder a terminal is sitting in)."""
    script = ai_dir / "scripts" / ("uninstall.ps1" if c.WINDOWS else "uninstall.sh")
    if c.WINDOWS:
        return f'powershell -ExecutionPolicy Bypass -File "{script}"'
    return c.short(script)


def main(argv=None):
    args = parse(argv if argv is not None else sys.argv[1:])
    c.VERBOSE = args.verbose
    if args.list:
        try:
            print()
            print("\n".join(country_table(THIS_REPO)))
            print()
            return 0
        except Stop as e:
            print(f"  {c.RED}Could not list the countries:{c.RESET} {e}")
            return 1
    started = time.time()
    dest = ai_dir = None
    try:
        if args.country:                 # a typo in a country code stops here, before anything starts
            resolve_countries(args, THIS_REPO)
        dest, og_home = preflight(args)
        repairing = (dest / "manifest.json").is_file()
        if not (args.country or args.og or args.clews):
            if repairing:
                keep_what_is_installed(args, dest)
            else:
                ask_countries(args)
        c.log_to(dest / "install.log")
        if not c.VERBOSE:
            print()
            if repairing:
                print(f"  Checking MUIOGO-AI in {c.short(dest)}: finished parts are skipped, missing ones added.")
            else:
                print(f"  Installing MUIOGO-AI in {c.short(dest)}")
                print("  The first time takes about 10 to 15 minutes.")
            print("  To see every detail, add --verbose.")
            print()
            for n in c.take_notes():
                print(f"  {c.YELLOW}note:{c.RESET} {n.strip()}")
        begin("1/5  Assistant tools (MUIOGO-AI)")
        uv, ai_dir, runtime, runtime_muiogo = step_muiogo_ai(dest)
        og_keys, clews_keys = resolve_countries(args, ai_dir)
        if args.update:
            for path in sorted((og_home / "og-models").glob("*")):
                key = "og-" + path.name.rsplit("-", 1)[-1].lower()
                if (path / ".git").is_dir() and key not in og_keys:
                    og_keys.append(key)
            if not og_keys:
                c.warn(f"--update: no OG models found under {og_home / 'og-models'}")
        end("ready")
        if c.WINDOWS and not c.VERBOSE and not (dest / "MUIOGO" / "API" / "app.py").is_file():
            print(f"  {c.YELLOW}note:{c.RESET} MUIOGO's own installer may open a browser tab; you can close it.")
        begin("2/5  MUIOGO, the modelling app")
        muiogo_dir = step_muiogo(args, dest, og_home, ai_dir, uv)
        end(SUMMARY.get("muiogo", "ready"))
        og_names = country_names(ai_dir, og_keys)
        begin(f"3/5  Economy model: {og_names} (OG)" if og_keys else "3/5  Economy models (OG)")
        models = step_og(args, dest, og_home, og_keys)
        end(SUMMARY.get("og", "ready"))
        begin("4/5  Link between the energy and economy models")
        link_dir = step_link(args, dest, og_home, models)
        end(SUMMARY.get("link", "ready"))
        clews_names = country_names(ai_dir, clews_keys)
        begin(f"5/5  Energy model: {clews_names} (CLEWs)" if clews_keys else "5/5  Energy models (CLEWs)")
        step(5, "Register with MUIOGO and check everything")
        CURRENT[0] = "verify"
        start_server(muiogo_dir, og_home, args.port, dest)
        clews_cases = install_clews(args, dest, ai_dir, clews_keys)
        end(SUMMARY.get("clews", "installed" if clews_keys else "none chosen"))
        begin("Final check: a test run, and all parts connect")
        register_og(args, og_home, models)
        if args.no_verify:
            record("verify", "SKIP", "--no-verify")
            SUMMARY["verify"] = "skipped (--no-verify)"
        else:
            verify(args, dest, og_home, muiogo_dir, link_dir, models)
        cleanup()
        failed_so_far = any(state == "FAIL" for _, state, _ in STEPS)
        end(SUMMARY.get("verify", "problems found" if failed_so_far else "passed"),
            c.RED if failed_so_far else None)
        begin("The muiogo-ai command")
        manifest = write_manifest(dest, og_home, muiogo_dir, runtime, link_dir, models, clews_cases, args.port)
        write_launcher(dest, og_home, runtime_muiogo, manifest, args.port)
        launcher_ok = any(n == "launcher" and st == "OK" for n, st, _ in STEPS)
        end("ready" if launcher_ok else "not written", None if launcher_ok else c.YELLOW)
    except (Stop, KeyboardInterrupt, Exception) as e:  # noqa: BLE001 -- every failure gets a plain account
        cleanup()
        interrupted = isinstance(e, KeyboardInterrupt)
        if OPEN[0]:
            print(f"{c.RED}{'stopped' if interrupted else 'FAILED'}{c.RESET}")
            OPEN[0] = False
        if interrupted:
            print("\n  Stopped. Run the same command again to continue from where it stopped.")
            return 130
        if isinstance(e, BadInput):
            print()
            for line in str(e).splitlines():
                print(line if line.startswith("  ") else f"  {line}")
            print()
            return 2
        message = str(e) if isinstance(e, Stop) else f"an unexpected problem in step '{CURRENT[0]}': {e}"
        notes = c.take_notes()          # before report(), whose own lines would replace them
        record(CURRENT[0], "FAIL", message.splitlines()[0])
        report()
        print()
        print(f"  {c.RED}What went wrong:{c.RESET} {message.splitlines()[0]}")
        for line in message.splitlines()[1:]:
            print(line if line.startswith("  ") else f"  {line.strip()}")
        for n in notes:
            print(f"  {n.strip()}")
        if dest is not None and (dest / "install.log").is_file():
            print(f"  Every detail of this attempt is in {c.short(dest / 'install.log')}")
        print("  Nothing is lost. Fix the problem above if there is one, then run the same command")
        print("  again: it continues from where it stopped.")
        return 1

    report()
    failed = sum(1 for _, state, _ in STEPS if state == "FAIL")
    offer_skills(args, ai_dir)
    minutes, seconds = divmod(int(time.time() - started), 60)
    print()
    if failed:
        print(f"  {c.RED}{c.BOLD}{failed} part(s) did not pass: this installation is NOT ready.{c.RESET}")
        print(f"  See the notes above. Every detail is in {c.short(dest / 'install.log')}.")
        print("  Running the same command again is safe: finished parts are skipped.")
        return 1
    work_dir = c.short(dest / "MUIOGO-AI")
    print(f"  {c.GREEN}{c.BOLD}MUIOGO-AI is ready{c.RESET} ({minutes} min {seconds} s).")
    print()
    if c.WINDOWS and os.environ.get("MUIOGO_AI_GETTER"):
        # Started by the one-line getter, which runs in the person's own window and has the last
        # words there: it puts muiogo-ai on that window's PATH, moves it to the working folder,
        # and says how to start and how to remove.
        return 0
    print("  To start, open a NEW terminal window (so it finds the new muiogo-ai command) and type:")
    print()
    print(f"      cd {work_dir}")
    print("      claude")
    print()
    print('  Type "codex" instead of "claude" if Codex is your assistant; either one must already be')
    print("  installed on this computer. Then ask in plain words, for example: \"What can I do here?\"")
    print()
    print("  Check the installation at any time with:   muiogo-ai status")
    print("  To remove it, open a terminal in your home folder and run:")
    print(f"      {_uninstall_hint(dest, ai_dir)}")
    print("  It moves everything aside and deletes nothing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
