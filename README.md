# MUIOGO-AI

Run [MUIOGO](https://github.com/EAPD-DRB/MUIOGO) — the UN DESA modelling
interface for CLEWs and OG-Core — without the GUI, driven by AI skills:
install it, run scenarios, couple it with OG country models, and get
analytical outputs on demand.

Works on macOS, Linux and Windows.

## Install (about 15 minutes)

Open a terminal, paste one line, press Enter. Nothing to set up first and no administrator
rights: it gets git if the computer has none, downloads MUIOGO-AI into your home folder,
asks two questions (where to install: press Enter for your home folder; which countries: it
shows a table of what exists for each, press Enter for the Philippines), installs MUIOGO, the
countries' economy and energy models and the OG-CLEWS link, then checks it all works.

**Open a terminal:**
- **Windows:** press the Windows key, type `PowerShell`, press Enter.
- **macOS:** press Cmd+Space, type `Terminal`, press Enter.
- **Linux:** open your terminal application.

**Windows:**

```powershell
irm https://raw.githubusercontent.com/EAPD-DRB/MUIOGO-AI/main/scripts/get.ps1 | iex
```

**macOS or Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/EAPD-DRB/MUIOGO-AI/main/scripts/get.sh | sh
```

On a Mac without developer tools, macOS opens a window offering to install them (they include
git): click Install, and the line carries on by itself. On Linux without git, it tells you the
one command to install it.

For other countries, add them at the end. Windows:
`& ([scriptblock]::Create((irm https://raw.githubusercontent.com/EAPD-DRB/MUIOGO-AI/main/scripts/get.ps1))) --country PHL,ETH`;
macOS or Linux: `curl -fsSL .../get.sh | sh -s -- --country PHL,ETH`.

Pasting the same line again later updates MUIOGO-AI and checks the installation: finished parts
are skipped, missing or broken ones fixed.

### If the one line does not work: the same thing by hand

#### 1. Get git (once)

| macOS | Windows | Linux (Debian/Ubuntu) |
|---|---|---|
| `xcode-select --install` | `winget install --id Git.Git -e`, then close PowerShell and open a new one | `sudo apt install git` |

#### 2. Get MUIOGO-AI

Go to your home folder, download MUIOGO-AI there and go into it (starting in the home folder
matters on Windows, where a terminal can open in a protected system folder):

```bash
cd ~
```

```bash
git clone https://github.com/EAPD-DRB/MUIOGO-AI.git
```

```bash
cd MUIOGO-AI
```

If the clone says **"destination path 'MUIOGO-AI' already exists"**, you already have a copy:
run `cd MUIOGO-AI` and then `git pull` to bring it up to date.

#### 3. Install

macOS or Linux:

```bash
./scripts/install.sh --country PHL
```

Windows:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 --country PHL
```

This installs MUIOGO, the Philippines (its OG economy model and its CLEWs energy model) and
the OG-CLEWS link, and checks that everything works before finishing. Without `--country` it
shows the table of countries and asks (Enter means the Philippines).

`--country` takes one or more three-letter codes (`--country PHL,ETH`) and installs whatever
exists for each: its OG economy model, its CLEWs energy model, or both. A country with only an
economy model can run OG on its own; coupling needs both. To see which countries are covered and
which can be coupled, without installing anything:

```bash
./scripts/install.sh --list
```

(Windows: `powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 --list`.) To see every
step of an installation in detail, add `--verbose`. You
don't need Python or anything else beforehand: if the computer has no Python, the installer
gets one.

It first asks where everything should live. Press Enter to accept the suggested folder
(`muiogoai` in your home folder) or type another. The location is permanent, so pick one
outside any git checkout and with a few gigabytes free. (Scripted runs pass `--dest`.) On
Windows, MUIOGO's own installer may open a browser tab near the end; you can close it.

It finishes with **"MUIOGO-AI is installed and verified"**. If a step fails, it says which
and why; running the same command again is safe and picks up where it stopped.

There is one installation per machine. Running the installer again repairs or completes it;
to start over, run the uninstaller first (`./scripts/uninstall.sh`, or on Windows
`powershell -ExecutionPolicy Bypass -File .\scripts\uninstall.ps1`). It moves everything
aside and deletes nothing. The installation is self-contained: it never touches, and is never
affected by, MUIOGO or OG model checkouts you keep for your own work.

At the end it offers to install the modelling skills for use outside this repository. You can
say no and do it later (see below).

## The AI skills

The skills teach an AI assistant how to build, calibrate, run, and review these
models. **Inside this repository there is nothing to install** — open it in
Claude Code or Codex (`cd MUIOGO-AI`, then `claude` or `codex`) and the skills
are already active. Ask for what you want in plain language, for example
*"assess the calibration of this CLEWs model"* or *"run the preflight checks
before I start this solve"*.

New to this? [docs/USING_THE_SKILLS.md](docs/USING_THE_SKILLS.md) walks through
three worked examples with the exact prompts to type.

To use them in your own model repositories too:

```bash
./scripts/install-skills.sh
```

(Windows: `powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1`.)

It asks which assistant you use (Claude Code, Codex, both, or a folder you
name) and copies the skills there; restart your assistant afterwards.

See [SKILLS.md](SKILLS.md) for the full list and what each one does.

## Start MUIOGO

```bash
muiogo-ai serve --detach
```

Leave that window open. For the web interface, open
[http://127.0.0.1:5102](http://127.0.0.1:5102) in your browser. Press
Ctrl+C in the terminal to stop.

## Update a country model

Country models (OG-PHL and the others) keep improving upstream. To see whether
a newer version exists, open MUIOGO's **OG-Core** page and click the refresh
icon on the model's card ("Check for updates"). If it says a newer version is
available, stop MUIOGO and run the installer in update mode from the
`MUIOGO-AI` folder:

```bash
muiogo-ai stop
```

```bash
./scripts/install.sh --update
```

(Windows: `powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 --update`.)

It pulls the latest version of every model installed here, rebuilds each one's
environment (a few minutes per model), and refreshes MUIOGO's registry. Models
with local changes are left alone and reported. Then start MUIOGO again.

The card's own "Update" button is not offered for these models yet: MUIOGO will
not pull over a folder it did not clone itself, to protect people's development
copies. The installer knows these folders are its own, so it can.

## If something goes wrong

- **"destination path 'MUIOGO-AI' already exists and is not an empty
  directory"** — the folder is already there, usually because the clone was run
  twice. Nothing is wrong. Check what it is:

  ```bash
  git -C MUIOGO-AI remote -v
  ```

  If that prints `EAPD-DRB/MUIOGO-AI`, it is the right thing — carry on with
  `cd MUIOGO-AI && git pull` and then the installer. If it prints something
  else, or nothing at all, move it out of the way (don't delete it — it may be
  someone's work) and clone again:

  ```bash
  mv MUIOGO-AI MUIOGO-AI.old
  ```
- **"port … is already in use"** — add `--port 5103` to the command. (The installed runtime uses 5102; 5002 is left for a MUIOGO you run yourself.)
- **A message about conda** — run `conda deactivate` and try again.
- Still stuck? The installer writes logs into the install directory
  (`~/muiogoai` unless you chose another) — share the newest `.log` file when
  asking for help.

## Uninstall

```bash
./scripts/uninstall.sh
```

It stops the server and **moves** the installation aside
(`~/muiogoai` becomes `~/muiogoai.removed-<timestamp>`, with the launcher and
world record tucked inside) — nothing is deleted. Check the moved folder,
then delete it yourself when you are sure. Your own model checkouts, the
shared registry, and any `muiogo` command you installed yourself are never
touched.

## Manual installation

The installer above just runs each project's own installer for you. To do it
by hand instead:

1. **MUIOGO** — follow the install instructions in the
   [MUIOGO README](https://github.com/EAPD-DRB/MUIOGO#installation).
2. **An OG country model** — use the OG-Core universal installer:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/PSLmodels/OG-Core/master/scripts/install.sh -o og-install.sh
   bash og-install.sh --repo og-phl --dest ~/.muiogo/og-models --yes
   ```

3. **ogclews-link** — clone it and run its setup:

   ```bash
   git clone https://github.com/marcelolafleur/ogclews-link.git
   cd ogclews-link && ./scripts/setup.sh --og-path ~/.muiogo/og-models/OG-PHL
   ```

## For contributors

- Layout: `docs/` (scope and design), `.agents/skills/` (the skills;
  `.claude/skills/` holds an identical copy of each), [SKILLS.md](SKILLS.md) (the
  catalogue), `client/` (Python client + `muiogo` CLI), `clews/` (country
  catalog), `experiments/` (studies).
- Start with [docs/SCOPE.md](docs/SCOPE.md); install details are in
  [docs/INSTALL_DESIGN.md](docs/INSTALL_DESIGN.md).
- One hard rule: talk to MUIOGO over HTTP only — never import its backend
  code. Process is light: push to `main`, branch when you want review.

## License

Apache License 2.0 (`LICENSE`), same as MUIOGO.
