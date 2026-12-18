"""MUIOGO-AI skills installer (macOS, Linux and Windows).

You do NOT need this to use the skills inside this repository: they live in
.agents/skills/ (read by Codex) with identical copies in .claude/skills/ (read
by Claude Code), so both assistants pick them up automatically when you work here.

Use this to make the skills available EVERYWHERE ELSE -- your own model
repositories, or every project you open:
  1. Read the catalogue in .agents/skills/ (one folder per skill)
  2. Ask which assistant you use (or take --tool / --dir)
  3. Copy the selected skills there, replacing any older copy
  4. Report what was installed

Skills are plain folders of Markdown and helper scripts. Nothing is installed
system-wide and nothing is downloaded. Besides the target folder, this writes
only <target>-old/<date>/ beside it (old copies it moved aside) and, for Codex,
moves old copies out of ~/.codex/skills into ~/.codex/skills-old/<date>/.

Run it through its launcher, which finds a Python first:
  macOS, Linux : ./scripts/install-skills.sh [options]
  Windows      : powershell -ExecutionPolicy Bypass -File .\\scripts\\install-skills.ps1 [options]

Standard library only, Python 3.8 or newer.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _common import (BOLD, DIM, GREEN, RED, RESET, WINDOWS, YELLOW, ask, fail,  # noqa: E402
                     hr_thick, ok, section, show_cmd)

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
SKILLS_DIR = PROJECT_ROOT / ".agents" / "skills"
CLAUDE_LINK_DIR = PROJECT_ROOT / ".claude" / "skills"
RETIRED_FILE = SCRIPT_DIR / "RETIRED_SKILLS"

# How to run this script again, as the person would type it on this system.
SELF = (r"powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1" if WINDOWS
        else "./scripts/install-skills.sh")

# ── Assistant catalogue ───────────────────────────────────────────────────────
# Each entry: (KEY, DISPLAY NAME, SKILLS DIRECTORY)
HOME = Path.home()
ASSISTANTS = (
    ("claude", "Claude Code", HOME / ".claude" / "skills"),
    ("codex", "Codex", HOME / ".agents" / "skills"),
)
CODEX_AGENTS_DIR = HOME / ".agents" / "skills"
CODEX_LEGACY_DIR = HOME / ".codex" / "skills"

USAGE = """MUIOGO-AI skills installer (macOS, Linux and Windows).

Usage:
  {self} [options]

Options:
  -h, --help              Show this message and exit.
      --list              Print the skill catalogue (human-readable) and exit.
      --list-json         Print the skill catalogue as JSON and exit.
      --sync              Refresh this repo's .claude/skills copies from
                          .agents/skills and exit. Run after adding, renaming or
                          editing a skill. (--relink is accepted as an alias.)
      --check             Report whether the two copies match; exit 1 if not.
  -y, --yes               Auto-confirm every prompt (non-interactive). Requires
                          --tool or --dir, since the assistant cannot be guessed.
      --tool KEY          Install for a known assistant: claude, codex, or both.
      --dir DIR           Install into a folder you name (repeatable via commas).
      --only NAMES        Install just these skills (comma-separated; see --list).
                          Default: every skill in the catalogue.

Examples:
  {self}                                          # interactive
  {self} --tool claude                            # menu skipped
  {self} --tool both --yes                        # hands-free, both assistants
  {self} --dir ~/.config/myassistant/skills       # somewhere else
  {self} --only og-run --tool claude              # one skill
"""


# ── Output ────────────────────────────────────────────────────────────────────

def note_moved(name, text):
    print(f"  {YELLOW}~{RESET} {name:<34} {text}", flush=True)


def err(text):
    print(f"{RED}ERROR:{RESET} {text}", file=sys.stderr, flush=True)
    sys.exit(2)


def has_terminal():
    """Whether there is a person at a keyboard to answer (bash: [ -r /dev/tty ])."""
    if sys.stdin and sys.stdin.isatty():
        return True
    if not WINDOWS:
        try:
            with open("/dev/tty", "r"):
                return True
        except OSError:
            return False
    return False


# ── Comparing and moving ──────────────────────────────────────────────────────

def tree_differences(a, b):
    """Lines describing how two trees differ (the `diff -rq` test); empty when identical."""
    a, b = Path(a), Path(b)
    out = []
    for p in (a, b):
        if not p.exists():
            out.append(f"diff: {p}: No such file or directory")
    if out:
        return out
    if a.is_file() and b.is_file():
        return [] if files_equal(a, b) else [f"Files {a} and {b} differ"]
    if a.is_dir() != b.is_dir():
        kinds = ("a directory" if a.is_dir() else "a regular file",
                 "a directory" if b.is_dir() else "a regular file")
        return [f"File {a} is {kinds[0]} while file {b} is {kinds[1]}"]
    names_a = set(os.listdir(a))
    names_b = set(os.listdir(b))
    for name in sorted(names_a | names_b):
        pa, pb = a / name, b / name
        if name not in names_b:
            out.append(f"Only in {a}: {name}")
        elif name not in names_a:
            out.append(f"Only in {b}: {name}")
        elif pa.is_dir() and pb.is_dir():
            out.extend(tree_differences(pa, pb))
        elif pa.is_dir() or pb.is_dir():
            kinds = ("a directory" if pa.is_dir() else "a regular file",
                     "a directory" if pb.is_dir() else "a regular file")
            out.append(f"File {pa} is {kinds[0]} while file {pb} is {kinds[1]}")
        elif not files_equal(pa, pb):
            out.append(f"Files {pa} and {pb} differ")
    return out


def files_equal(a, b):
    """Byte-for-byte equality (the `cmp -s` test)."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            while True:
                ca, cb = fa.read(1 << 16), fb.read(1 << 16)
                if ca != cb:
                    return False
                if not ca:
                    return True
    except OSError:
        return False


def old_dir_for(dest, stamp):
    """<dest>-old/<stamp>, beside dest: outside it, because both assistants load every
    sub-folder that holds a SKILL.md, whatever its name."""
    dest = Path(dest)
    return dest.parent / f"{dest.name}-old" / stamp


def move_aside(src, target_dir):
    """Move src into target_dir (created if needed). True when it moved; never deletes."""
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(target_dir / Path(src).name))
        return True
    except OSError:
        return False


def copy_skill(src, dst):
    """A real copy of one skill folder (no links: they break on Windows clones).
    On macOS and Linux this keeps the helper scripts' executable bits."""
    try:
        shutil.copytree(str(src), str(dst), symlinks=False)
        return True
    except (OSError, shutil.Error):
        return False


def rebuild_remove(path):
    """Remove a folder of generated copies, read-only files included (Windows)."""
    def _retry(func, p, _info):
        try:
            os.chmod(p, 0o700)
            func(p)
        except OSError:
            pass
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_retry)
    else:
        shutil.rmtree(path, onerror=_retry)


# Files that live beside the skills rather than inside one. The skills reference
# WORLD_DISCIPLINE.md as ../WORLD_DISCIPLINE.md, so it has to travel with them or
# the rule they point at is unreachable from where they are installed.
def copy_shared_files(dest, stamp):
    dest = Path(dest)
    for f in sorted(SKILLS_DIR.glob("*.md")):
        if f.name.startswith(".") or not f.is_file():
            continue
        target = dest / f.name
        # A differing copy is moved aside first, like a skill, never overwritten.
        if (target.exists() or target.is_symlink()) and not files_equal(f, target):
            old = old_dir_for(dest, stamp)
            if move_aside(target, old):
                note_moved(f.name, f"updated — old copy in {old}")
            else:
                fail(f.name, "could not move the old copy aside; left untouched")
                continue
        try:
            shutil.copy(str(f), str(target))
        except OSError:
            fail(f.name, "copy failed")


# ── The catalogue ─────────────────────────────────────────────────────────────

def read_catalogue():
    if not SKILLS_DIR.is_dir():
        err(f"no skills folder at {SKILLS_DIR}")
    available = sorted(d.name for d in SKILLS_DIR.iterdir()
                       if not d.name.startswith(".") and d.is_dir() and (d / "SKILL.md").is_file())
    if not available:
        err(f"no skills found in {SKILLS_DIR}")
    return available


def retired_names():
    """Skills and files earlier versions installed that no longer ship."""
    try:
        lines = RETIRED_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [s.strip() for s in lines if s.strip() and not s.strip().startswith("#")]


def skill_desc(name):
    """One-line description from a skill's SKILL.md frontmatter."""
    try:
        text = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return ""
    d = re.search(r"^description:\s*(.*?)(?=^[a-zA-Z_-]+:|\Z)", m.group(1), re.S | re.M)
    if not d:
        return ""
    desc = " ".join(d.group(1).replace(">-", "").replace('"', "").split())
    sentence = re.split(r"(?<=[.!?])\s", desc)[0]
    return sentence[:96]


# ── Modes that exit early ─────────────────────────────────────────────────────

# In-repo copies for Claude Code (.claude/skills). Real copies, not symlinks: a
# Windows clone made without core.symlinks turns a symlink into a text file holding
# its target, which would silently disable every repo-scoped skill. The whole set is
# well under a megabyte, so duplication is cheaper than that failure mode.
# .agents/skills stays the single source of truth.
def do_check(available):
    section("Checking .claude/skills against .agents/skills")
    diffs = tree_differences(SKILLS_DIR, CLAUDE_LINK_DIR)
    if not diffs:
        ok("in sync", f"{len(available)} skills")
        return 0
    for line in diffs:
        print(f"  {line}")
    print()
    print(f"  out of sync — run: {SELF} --sync")
    return 1


def untracked_in_claude_dir():
    """Whether .claude/skills holds files git does not know about (a rebuild would lose them)."""
    try:
        r = subprocess.run(["git", "-C", str(PROJECT_ROOT), "status", "--porcelain",
                            "--untracked-files=all", "--", ".claude/skills"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any(line.startswith("??") for line in r.stdout.splitlines())


def do_sync(available, stamp):
    # The folder holds generated copies: uncommitted edits to tracked files are
    # discarded (git still has the committed version); refuse only if the folder
    # holds files git does not know about, which a rebuild would lose.
    if untracked_in_claude_dir():
        err(".claude/skills holds files git does not track; move them before --sync (it rebuilds the folder)")
    section("Refreshing .claude/skills from .agents/skills")
    # The copies are tracked by git, so rebuilding them from .agents/skills is safe.
    if CLAUDE_LINK_DIR.exists():
        rebuild_remove(str(CLAUDE_LINK_DIR))
    try:
        CLAUDE_LINK_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        err(f"cannot create {CLAUDE_LINK_DIR}")
    copy_shared_files(CLAUDE_LINK_DIR, stamp)
    for s in available:
        copy_skill(SKILLS_DIR / s, CLAUDE_LINK_DIR / s)
        if (CLAUDE_LINK_DIR / s / "SKILL.md").is_file():
            ok(s)
        else:
            fail(s, "copy incomplete")
    print()
    print(f"  {len(available)} skills copied into .claude/skills")
    return 0


def do_list(available):
    print(f"  {BOLD}{'SKILL':<30} {'WHAT IT DOES'}{RESET}")
    for s in available:
        print(f"  {s:<30} {skill_desc(s)}")
    return 0


def do_list_json(available):
    lines = ['{', '  "schema_version": 1,', '  "skills": [']
    for i, s in enumerate(available):
        comma = "," if i < len(available) - 1 else ""
        lines.append(f'    {{ "name": {json.dumps(s, ensure_ascii=False)}, '
                     f'"description": {json.dumps(skill_desc(s), ensure_ascii=False)} }}{comma}')
    lines += ['  ]', '}']
    print("\n".join(lines))
    return 0


# ── Where to install ──────────────────────────────────────────────────────────

def choose_assistant_interactive(n_selected):
    """The folders to install into, or exits when the person keeps the skills here."""
    if not has_terminal():
        print(f"{RED}ERROR:{RESET} no --tool/--dir given and there is no terminal to ask on.",
              file=sys.stderr)
        sys.exit(2)
    print()
    hr_thick()
    print(f"  {BOLD}MUIOGO-AI Skills Installer{RESET}")
    hr_thick()
    print(f"  {n_selected} skills are ready.")
    print()
    print("  These skills ALREADY WORK inside this repository — open it in Claude Code")
    print("  or Codex and they load automatically. Installing a copy is only needed to")
    print("  use them in your other projects.")
    print()
    print(f"    1) Keep them in this repository only {DIM}(default){RESET}")
    print(f"       {DIM}available whenever you work in this repo; nothing is copied{RESET}")
    choice_dirs = []
    for i, (_key, name, folder) in enumerate(ASSISTANTS, start=2):
        print(f"    {i}) Also install for {name:<12} {DIM}{folder}{RESET}")
        print(f"       {DIM}available in every project you open{RESET}")
        choice_dirs.append(str(folder))
    both_choice = len(ASSISTANTS) + 2
    print(f"    {both_choice}) Also install for both assistants")
    print()
    while True:
        answer = ask(f"  Choice [1-{both_choice}], or Enter to keep them here: ")
        choice = "1" if answer is None else answer.strip()
        if not choice:
            choice = "1"
        if not choice.isdigit():
            print("  Please enter a number.")
            continue
        n = int(choice)
        if n < 1 or n > both_choice:
            print("  Out of range.")
            continue
        if n == 1:
            print()
            print(f"  {GREEN}Kept in this repository.{RESET} The skills load whenever you open it")
            print("  in Claude Code or Codex — nothing was copied elsewhere.")
            print()
            print("  To make them available in your other projects later:")
            show_cmd(SELF)
            sys.exit(0)
        if n == both_choice:
            return choice_dirs
        return [choice_dirs[n - 2]]


def norm(path):
    """A path in a form two spellings of one folder share (for comparing, not for use)."""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))


# ── Main ──────────────────────────────────────────────────────────────────────

def parse_args(argv):
    opts = {"tool": "", "dirs": "", "only": "", "yes": False, "list": False,
            "list_json": False, "sync": False, "check": False}
    valued = {"--tool": "tool", "--dir": "dirs", "--only": "only"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in valued:
            if i + 1 >= len(argv):
                print(f"Option {a} needs a value", file=sys.stderr)
                sys.exit(1)
            opts[valued[a]] = argv[i + 1]
            i += 2
            continue
        if a in ("-y", "--yes"):
            opts["yes"] = True
        elif a == "--list":
            opts["list"] = True
        elif a == "--list-json":
            opts["list_json"] = True
        elif a in ("--sync", "--relink"):
            opts["sync"] = True
        elif a == "--check":
            opts["check"] = True
        elif a in ("-h", "--help"):
            print(USAGE.format(self=SELF), end="")
            sys.exit(0)
        else:
            print(f"Unknown option: {a}", file=sys.stderr)
            sys.exit(1)
        i += 1
    return opts


def main(argv=None):
    opts = parse_args(sys.argv[1:] if argv is None else argv)
    stamp = time.strftime("%Y%m%d-%H%M%S")

    available = read_catalogue()
    if opts["check"]:
        return do_check(available)
    if opts["sync"]:
        return do_sync(available, stamp)
    if opts["list"]:
        return do_list(available)
    if opts["list_json"]:
        return do_list_json(available)

    # ── Which skills ──
    if opts["only"]:
        selected = []
        for w in opts["only"].split(","):
            w = "".join(w.split())
            if not w:
                continue
            if w not in available:
                err(f"no such skill: '{w}' (see --list)")
            selected.append(w)
        if not selected:
            err("--only given but no skill names parsed")
    else:
        selected = list(available)

    # ── Where to install ──
    if opts["dirs"]:
        targets = opts["dirs"].split(",")
    else:
        tool = opts["tool"]
        if tool == "both":
            targets = [str(folder) for _k, _n, folder in ASSISTANTS]
        elif tool == "":
            if opts["yes"]:
                err("--yes needs --tool (claude|codex|both) or --dir: the assistant cannot be guessed.")
            targets = choose_assistant_interactive(len(selected))
        else:
            match = [folder for key, _n, folder in ASSISTANTS if key == tool]
            if not match:
                err(f"unknown --tool '{tool}'. Known: claude, codex, both (or use --dir).")
            targets = [str(match[0])]

    # ── Install ──
    start = time.time()
    installed = 0
    failed = 0
    agents_installed = None     # what went into ~/.agents/skills, when it was a target
    retired = retired_names()

    for raw in targets:
        raw = raw.strip()
        if not raw:
            continue
        dest = Path(os.path.expanduser(raw))

        # Refresh any catalogue skill already installed here too, so a folder is never
        # left half old, half new (an older skill may link to a file that changed).
        to_install = list(selected)
        for a in available:
            if (dest / a).exists() and a not in to_install:
                to_install.append(a)
        if norm(dest) == norm(CODEX_AGENTS_DIR):
            agents_installed = list(to_install)
        section(f"Installing {len(to_install)} skills into {dest}")
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError:
            fail(str(dest), "cannot create folder")
            failed += 1
            continue
        copy_shared_files(dest, stamp)
        # Old copies are moved, never deleted, to <skills folder>-old/<date>/ beside the
        # skills folder: outside it, because both assistants load every sub-folder that
        # holds a SKILL.md, whatever its name.
        old_dir = old_dir_for(dest, stamp)

        def move_old(name, why):
            nonlocal failed
            if move_aside(dest / name, old_dir):
                note_moved(name, f"{why} — old copy in {old_dir}")
                return True
            fail(name, "could not move the old copy aside; left untouched")
            failed += 1
            return False

        for old in retired:
            if (dest / old).exists():
                move_old(old, "no longer ships")
        # Each skill replaces any installed copy; a copy that differs is moved first.
        for s in to_install:
            if (dest / s).exists():
                if not tree_differences(SKILLS_DIR / s, dest / s):
                    ok(s)
                    installed += 1
                    continue
                if not move_old(s, "updated"):
                    continue
            if copy_skill(SKILLS_DIR / s, dest / s):
                ok(s)
                installed += 1
            else:
                fail(s, "copy failed")
                failed += 1

    # Earlier versions installed Codex skills into ~/.codex/skills. Codex also reads
    # that folder, so old copies there would load next to the new ones: move any
    # catalogue or retired skill found there to ~/.codex/skills-old/<date>/.
    if agents_installed is not None and CODEX_LEGACY_DIR.is_dir():
        # Only what was just installed in ~/.agents/skills, plus retired names, so an
        # --only run never takes away a skill Codex could still see.
        legacy_old = HOME / ".codex" / "skills-old" / stamp
        for n in agents_installed + retired:
            if (CODEX_LEGACY_DIR / n).exists():
                if move_aside(CODEX_LEGACY_DIR / n, legacy_old):
                    note_moved(n, f"old Codex copy moved to {legacy_old}")
                else:
                    fail(n, "could not move the old Codex copy aside; left untouched")

    # ── Summary ──
    elapsed = int(time.time() - start)
    print()
    hr_thick()
    print(f"  {BOLD}Summary{RESET}")
    hr_thick()
    print(f"  Installed : {installed}")
    if failed > 0:
        print(f"  Failed    : {failed}")
    print(f"  Elapsed   : {elapsed}s")
    print()

    if installed > 0 and failed == 0:
        print(f"  {GREEN}{BOLD}Skills installed.{RESET}")
        print()
        print("  Restart your assistant (or reload the window) so it picks them up, then")
        print("  ask for the job in plain language, for example:")
        print(f"    {DIM}\"assess the calibration of this CLEWs model\"{RESET}")
        print(f"    {DIM}\"run the preflight checks before I start this solve\"{RESET}")
        print()
        print("  Catalogue and descriptions : SKILLS.md")
        return 0
    if installed > 0:
        print(f"  {YELLOW}{BOLD}Some skills did not install -- review the output above.{RESET}")
        return 1
    print(f"  {RED}{BOLD}Nothing was installed -- review the output above.{RESET}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
