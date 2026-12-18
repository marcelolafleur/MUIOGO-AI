---
name: og-run
description: >-
  Installs and runs an OG-Core model (OG-Core or a country repo such as OG-USA, PHL, ZAF, IDN, BRA,
  ETH) the way its users do, checks the environment before a run, monitors it and collects the
  output with its provenance. Use when asked to run, solve or re-run an OG model, produce a
  baseline or reform, test or benchmark a code change, or check whether the model fails, or when
  another task needs OG output that does not exist yet. Calibrating is og-country-calibration; a
  failing solve is og-solver-diagnosis; presenting results is og-scenario-report.
---

# Run an OG-Core model

## Running the model

Install each model with OG-Core's installer and run it from that copy's environment. Two kinds of
run:

- **The repo's own results** (testing a code change, reporting a bug, validating a calibration):
  the repo's example script unchanged, in a copy made for that commit. Tuning uses the repo's own
  tuning script, and tests run in such a copy with the repo's own test command.
- **Your own scenarios** (a policy question): a scenario script made from the example, in a folder
  of its own, with its results and a record of what made them beside it
  ([Your own scenarios](#your-own-scenarios)).

A run made any other way cannot be reproduced or compared, so its numbers do not count; to
investigate, read the saved output. A baseline takes under ten minutes. Detail, and what to do when
it is tempting to step off this path: [og-run-rules.md](references/og-run-rules.md).

An OG solve takes minutes, uses parallel worker processes, and has two stages (steady state, then
transition path). Say what you are about to run and how long it should take before starting it.

## Install

Follow `scripts/QUICK_INSTALL.md` in OG-Core:

```bash
curl -fsSL https://raw.githubusercontent.com/PSLmodels/OG-Core/master/scripts/install.sh -o install.sh
mkdir -p <new parent folder>
bash install.sh --repo <key> --dest <new parent folder> --yes     # --list shows the keys
# a branch, fork or local clone, into its own folder:
bash install.sh --repo-url <git URL or clone> --branch <branch> --dest <another new folder> --yes
```

On Windows (PowerShell), the same with `install.ps1`:

```powershell
Invoke-WebRequest -UseBasicParsing -Uri https://raw.githubusercontent.com/PSLmodels/OG-Core/master/scripts/install.ps1 -OutFile install.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Repo <key> -Dest <new parent folder> -Yes
```

The installer clones the repo, runs `uv sync --extra dev` and checks the import. Create the parent
folder first and run the installer from it, so its log sits beside the copy. Use a new folder for
every commit; never install over a checkout that holds someone's work.

The installer names the package from the last part of the URL (lowercased, hyphens dropped) and
checks that it imports, so install from a clone whose folder is named like the repo (`OG-<XXX>`),
not from a worktree or a folder such as `OG-<XXX>-demo`, which installs but fails the import check.
A copy is tied to the commit it cloned: when the branch moves, install the new commit into a new
folder rather than pulling inside the copy.

## Check before a run

Confirm the run will use the code you mean:

- the branch and commit of every repo involved are the ones the task names;
- the model's interpreter (`<copy>/.venv/bin/python`, on Windows `<copy>\.venv\Scripts\python.exe`)
  imports the country package and ogcore from inside that copy, from the folder the run starts in,
  with nothing on `PYTHONPATH`;
- ogcore is the build the repo's `uv.lock` pins, and the packaged parameters load on it.

With `--strict`, for the repo's own results, three more: the copy was made by OG-Core's installer,
it has not been pulled or checked out since, and the script is one the repo ships, unchanged
(`git status` clean). Without it these are notes: a scenario script of your own, or a model the user
chose to update, is normal.

`scripts/preflight.py` (standard library only, read-only) does these checks in one call and prints
GO or NO-GO. Any Python 3 runs it; the model's own interpreter is always there (on Windows,
`<copy>\.venv\Scripts\python.exe` in place of `python3`):

```bash
python3 scripts/preflight.py \
  --check <copy>/OG-PHL::ogphl,ogcore \
  --run-cwd <copy>/OG-PHL \
  --entry-script <copy>/OG-PHL/examples/run_og_phl.py \
  --params-json <copy>/OG-PHL/ogphl/ogphl_default_parameters.json
# add --strict for the repo's own results; for a scenario, --entry-script names your script
```

A script that loads several parameter files (the multi-industry examples load the defaults, then the
multi-industry file on top) gets `--params-json` once per file, in that order.

For a coupled run with a second environment (ogclews-link), pass one `--check` per environment,
with the OG side's interpreter from the model registry; the link's environment must not import
ogcore. A NO-GO names what to fix; fix the environment rather than working around it with
`sys.path` or `PYTHONPATH`. If a fresh run reproduces a number from a run known to be buggy, assume
the wrong code ran and check again before using it.

## Launch

Country repos ship example scripts that define the baseline and the reform; list `examples/` to
see them (`run_og_<xxx>.py`, and a multi-industry script on some branches). They take no
arguments. From the installed folder:

```bash
cd <copy>/OG-PHL
.venv/bin/python examples/run_og_phl.py
```

On Windows (PowerShell): `cd <copy>\OG-PHL`, then `.venv\Scripts\python.exe examples\run_og_phl.py`.

The script starts `min(cpu_count, 7)` workers, solves the baseline into
`examples/<...>/OUTPUT_BASELINE/`, applies the reform, solves it into `OUTPUT_REFORM/`, and stops
the workers. Each stage writes `SS/SS_vars.pkl`, `TPI/TPI_vars.pkl` and `model_params.pkl`.

Solver settings belong in the repo's packaged parameters: `TPI_outer_method="anderson"` and `nu`
0.2 or lower (some repos set Anderson but leave `nu` at 0.4). If the repo does not set them, run the
example as shipped and say so.

Things that bite in a session with no one at the keyboard:

- **The UN population token.** ogcore looks for it in order (check `ogcore/demographics.py` in your
  build): the `un_token` argument, `UN_API_TOKEN`, a per-user file (managed with `og-token`), a
  `un_api_token.txt` in the working folder (deprecated), then prompts when interactive or falls back
  to the EAPD-DRB Population-Data archive. A run that hangs early with no output:
  check this first.
- **Live data.** When online, some examples call `Calibration(p, update_from_api=True)`, which can
  overwrite curated values. Say whether the run was online.
- **Dask's memory manager.** A run that hangs at random with zero tasks processing, stopped at
  `client.scatter`, or that runs slow throughout: check whether your ogcore pauses Dask's memory
  manager while solving (OG-Core PR #1316); if not, turn it off in the run script
  (og-solver-diagnosis, class O).
- **`uv run` re-syncs to the lockfile.** In an installer copy that changes nothing. Where ogcore
  differs from the lockfile, `uv run` silently swaps it; use `.venv/bin/python` and check
  `ogcore.__version__, ogcore.__file__` first.

For a long run, start it in the background with output to a log, and monitor rather than
relaunching:

```bash
nohup .venv/bin/python -u examples/run_og_phl.py > run.log 2>&1 &
echo $! > run.pid
```

On Windows (PowerShell), the same with its process id:

```powershell
$p = Start-Process .venv\Scripts\python.exe -ArgumentList '-u','examples\run_og_phl.py' `
     -RedirectStandardOutput run.log -RedirectStandardError run.err -NoNewWindow -PassThru
$p.Id | Set-Content run.pid
```

- **Finished?** The transition logs `Time path iteration complete.` at the end.
- **Healthy?** Add up the CPU of all worker processes: during the transition they should keep the
  machine nearly full. One busy worker while the others wait points to a straggler
  (og-solver-diagnosis, class N).
- **On time?** Past about ten minutes for a baseline, check the setup before waiting longer.
- **Waiting for it to end:** by its process id, as the run rules say, not by a name pattern.

## Your own scenarios

A scenario is a script made from the country's example, and the script decides where its results
go. One scenario, one script, one folder: running it again replaces that folder's results; a new
scenario is a new script.

1. **Where.** If the environment names a place for scenarios (a workspace skill such as MUIOGO-AI's
   muiogo-workspace), use it; otherwise a folder of its own beside the installed copies, not inside
   one: `<parent folder>/og-runs/<OG-XXX>/<scenario>/`. A scenario inside a copy makes the copy look
   changed and is left behind when a new version is installed. The user may keep theirs anywhere.
2. **Copy** the example (the multi-industry one for coupled work) to `run_<scenario>.py` and change
   only what the scenario needs: the reform's parameters, or the baseline's when the question is
   about starting conditions. Keep the structure (worker pool, parameter loading, runner).
3. **Give it its own folder:** set `save_dir` to a folder only this scenario uses. In a folder of its
   own the script uses the folder itself (`save_dir = CUR_DIR`). A copy that keeps the example's
   `save_dir` (`<script folder>/<name>`) beside the example overwrites the example's results.
4. **Record what made the results:** add these lines right after `save_dir` is set, with the
   country package in place of `ogphl`. The script then writes `run_info.json` into its folder
   every time it runs, whoever runs it:

   ```python
   import datetime, json, os, shutil, subprocess, sys
   import ogcore, ogphl                      # the country package

   def _git(*args):
       try:
           return subprocess.run(["git", "-C", os.path.dirname(ogphl.__file__), *args],
                                 capture_output=True, text=True).stdout.strip() or None
       except OSError:
           return None

   os.makedirs(save_dir, exist_ok=True)
   with open(os.path.join(save_dir, "run_info.json"), "w") as f:
       json.dump({"script": os.path.basename(__file__),
                  "model": os.path.dirname(os.path.dirname(os.path.realpath(ogphl.__file__))),
                  "commit": _git("rev-parse", "HEAD"),
                  "local_changes": bool(_git("status", "--porcelain", "--untracked-files=no")),
                  "ogcore_version": ogcore.__version__,
                  "python": sys.version.split()[0],
                  "started": datetime.datetime.now().isoformat(timespec="seconds")}, f, indent=2)
   if os.path.dirname(os.path.realpath(__file__)) != os.path.realpath(save_dir):
       shutil.copy2(__file__, save_dir)      # the script travels with its results
   ```

5. **Run it** from the model's environment as above, with the check naming your script
   (`--entry-script`). Say what the scenario changed, and how long it should take: each scenario
   solves its own baseline and reform.

## Multi-industry runs

A freshly installed country model is single-industry. Coupled OG-CLEWS work needs multi-industry,
because a single-industry model has no electricity industry for an energy price to act on. The
calibrated multi-industry script ships on the default branch of some repos (OG-PHL's
`examples/run_og_phl_multi_industry.py` loads its packaged `ogphl_multi_industry_parameters.json`);
in others it lives on a branch, or the default branch carries only a demo under a similar name. Check what it loads, and use
og-multi-industry-calibration to judge whether the calibration is real. It may first solve its
steady state by continuation, and baseline plus reform take tens of minutes.

## Testing a code change

For a change to a country repo or to OG-Core itself: commit it on a branch, install that branch into
its own folder, and run the example there; install the base the same way and compare the saved
outputs. Tests run in the same installed copies with the repo's own command (CI's `-m "not local"`,
or `-m local` for the slow ones). Run one solve at a time when you compare timings. On a laptop the
same solve varies by up to about 10% from run to run, so one run per side cannot rank a change of
that size: repeat each side, reverse the order, and read Dask's per-task metrics
(`scheduler.cumulative_worker_metrics`, `thread-cpu` against `thread-noncpu`) before putting a gap
down to the code. On one model a 100-second gap traced to about 20–25 seconds of real cost; the rest
was noise [ETH] (history: ETH).

To test an unreleased OG-Core under a country model, pin it on a branch of the country repo
(`[tool.uv.sources]` with the commit, `uv lock`, commit) and install that branch; installing it into
an existing copy runs something nobody else can reproduce (og-solver-diagnosis, "Running against an
unreleased ogcore").

To check that an OG-Core change keeps the country models working:

1. **Can each country load on both sides?** Check each country's packaged parameters against the
   base and the changed ogcore (`--params-json` above). A country that does not load on one side
   cannot be compared; report it.
2. **Which base?** The commit the change starts from, not today's master, so that unrelated upstream
   changes stay out of the comparison.
3. **Same inputs on both sides:** run offline (`update_from_api=False`).
4. **Does the run reach the changed code?** A baseline may never touch it; add a reform that does.

Report per country the expected value, the base and the change, with the resource-constraint
error in the first period and after. A run that fails or differs goes to og-solver-diagnosis.
Writing the PR follows the repo's own contribution conventions.

## Collecting the results

A completed run leaves `OUTPUT_BASELINE/` and `OUTPUT_REFORM/`, with `run_info.json` and the script
beside them for a scenario. Keep them together and never edit files inside them; to redo a run,
re-solve. For a run of the repo's own example, write the same record next to its outputs (repo,
commit, ogcore version, script, whether it ran online, date). Report the scenario's changes with its
results.

## When a solve misbehaves

A run that dies at once is almost always the environment (interpreter, branch, data): check again.
One that will not converge, oscillates or returns implausible numbers has a diagnosable cause: use
og-solver-diagnosis rather than re-running on a guess.

## Related skills

og-country-calibration (which parameters to set and why), og-scenario-report (designing reforms,
presenting results), og-solver-diagnosis, og-clews-linked-run (coupling to the energy system; it ships with MUIOGO-AI). Inside
a MUIOGO installation, start with muiogo-workspace to find the installed models.
