---
name: og-clews-linked-run
description: "Runs coupled OG-CLEWS analyses through the OG-CLEWS link (oglink), feeding a country's CLEWs energy scenarios into its OG-Core macroeconomic model, and reports the economy-wide results. Use when asked what an energy, climate or CLEWs policy does to GDP, welfare or revenue, to couple the two models, or to run a named linkage experiment or channel (energy price, carbon, health, investment, demand)."
---

# Run coupled OG-CLEWS analyses

The link (`oglink`, installed at `<workspace>/ogclews-link`) is a separate tool with its own
environment. It is deliberately
ogcore-free: it never imports the macro model, it **subprocesses the OG model's
own interpreter**. So three environments are in play and must stay separate —
MUIOGO's, each OG country model's, and the link's.

For now this is the link MUIOGO-AI installs from ogclews-link, where the link is still being
developed (its version is pinned in `scripts/LINK_PIN`). MUIOGO also ships an older copy of the
link in `MUIOGO/oglink`, used by its own app; it will become the one copy once the link reaches a
release. Until then the two can give different results: say which one a result came from.

## Which world

This skill acts on **one** world: the runtime installation reached by `muiogo-ai`,
unless the user explicitly asked for their own live one (`muiogo-live`). Never use
bare `muiogo`, and never fall back to it. Every command prints a `world:` line to
stderr — read it, and name that world when you report results. The CLEWs runs you
feed the link and the OG models registered with it belong to that one world; never
mix paths from two. Full rules: `../WORLD_DISCIPLINE.md`.

Orient first (`muiogo-ai status`, see `muiogo-workspace`). It reports whether a link
and OG models are installed; without both, a coupled run is impossible and you
should say so rather than improvise.

## Check the prerequisites before anything else

This is where coupled runs actually fail, so check first. Everything goes through
`muiogo-ai link`, which finds the link, the runs and the models of this installation by
name; never type paths.

```bash
muiogo-ai link models
```

The link finds each OG model the way MUIOGO does: a link inside an installation reads
that installation's registered models and no other, so it cannot pick up a model from
another MUIOGO on the machine. A registry file (`./og_model_registry.json`, which the
installer also writes) only fills in models MUIOGO has not registered; `$OGLINK_MODEL_REGISTRY`
names a development override, and every run prints which source it used.

You need an OG model whose calibration is **multi-industry**, with electricity as its own
industry. The list says so for each model:

```
[x] og-phl  ogphl  0.1.1  calib=ogphl_multi_industry_parameters.json  couplable=1
```

`couplable=1` means the energy channels can act. `couplable=0` with

```
single-industry calibration -- no electricity industry; energy channels skip
```

means they would silently do nothing. A country repo that ships a multi-industry
parameter file (OG-PHL and OG-ETH do) is picked up automatically; one that does not is
single-industry. Never assume either way: read the flag.

Also read the qualifiers, not just the flag. A model can be couplable and still
approximate: a consumption good that is only partly electricity is reported as DILUTED,
meaning the demand-side wedge is a proxy. Pass that caveat on when you report results.

If it really is `couplable=0`, say so plainly rather than running anyway:

> The installed OG model is a single-industry calibration, so the energy channels
> would silently skip. A coupled energy-price run needs the multi-industry
> calibration. Shall I check whether one exists, or set one up?

Whether a real multi-industry calibration exists, and how to build one, is
`og-multi-industry-calibration`; running it is `og-run`.

## What you can run

```bash
muiogo-ai link list          # the named experiments
muiogo-ai link channels      # the transmission channels and their direction
```

Experiments compose channels into a question. The ones that ship:

| Experiment | The question it answers |
|---|---|
| `coupled` | the full soft-link: the CLEWS electricity price as a cost push plus a recycled household wedge, public investment, and health into OG; a $50/tCO2 carbon penalty emitted on the CLEWS side only; OG's discount rate and energy demand emitted back |
| `energy_price` | the demand-response channel at the country's real electricity price |
| `energy_price_tfp` | a controlled price rise via the electricity industry's productivity |
| `energy_cost_push` | the same rise as an inter-industry cost-push |
| `energy_full` | cost-push plus a recycled final-good wedge, both halves together |
| `clean_incidence` | who bears the electricity price — distributional incidence, revenue recycled |
| `carbon` | a carbon price as a shared lever: OG consumption tax and CLEWS emissions penalty |
| `health` | cleaner or dirtier air, source by source, from CLEWS PM2.5 emissions, into deaths and illness by year |
| `investment` | grid and transmission capex into public investment and public capital |
| `capital_intensity` | a permanent rise in the energy industry's capital share |
| `energy_capex` | a generation buildout financed by an investment tax credit |
| `demand`, `discount_rate`, `forward` | the OG→CLEWS direction in isolation, for testing the emit path |

Channels carry a direction — `clews->og` for a signal entering the economy,
`og->clews` for one returning to the energy system. The `og->clews` emitters run
*after* the reform solve, because they need its equilibrium. Until the link re-solves the
CLEWs side with what it emits (`STATUS.md` says a multi-pass run still degrades to one
pass), the emitted artifacts (carbon penalty, discount rate, energy demand) bind nothing in
this run; they matter only if a second CLEWs solve consumes them. So never describe an
emit-only lever as part of the macro result: `coupled`'s carbon penalty is CLEWs-side
only, and the macro headline contains no carbon-tax effect unless the OG-side tax channel
was included.

## Running one

```bash
muiogo-ai link baselines
muiogo-ai link run coupled --case <case> --base <base run> --reform <reform run>
```

`link run` takes names, not paths. It finds:
- the two CLEWs runs in this installation, and refuses with the list of solved runs if one
  has no results yet;
- the OG model (the only one installed, or `--country og-phl`);
- a **solved OG baseline** for it: the newest multi-industry one among the country's
  official example output and MUIOGO's OG runs (`link baselines` lists them, best first).
  The link then uses that model exactly as its owner built it and solves only the reform.
  If none exists, it says so: solve the country's multi-industry example first (`og-run`),
  or pass `--og-baseline none` to let the link build a baseline from the country's files,
  which replaces the country's calibrated population with its own download; say so if you do.

Results go to `<workspace>/link-runs/<experiment>/`. Options: `--og-baseline <folder>` to
use a specific solved run, `--out`, `--workers`; anything after `--` goes to the link
unchanged (for example `-- --params my-settings.json`).

- Settings (for example where the country's air pollution comes from, or the health
  phase-in) are changed without flags: put only what changes in `oglinkParams.json` in the
  CLEWs run folder, or pass `--params <file>`. Defaults and descriptions are in the link's
  `oglink/data/oglink_default_parameters.json`.

Country definitions beyond the packaged ones go in a countries file (see the link's
`oglink_countries.example.json`), passed with `-- --countries <file>`.

Before solving, the run prints what it will use and stops on a problem: the OG model and
where it was found, the settings each layer changed, and for the health channel the
change in outdoor air by source. Read those lines.

**Workers.** The command line defaults to 7 workers, so the command above runs in
parallel. Never pass `--workers 1`. A driver that builds `runtime.RunnerConfig` itself is
different: `num_workers` defaults to 1 there, and the link then creates no worker pool at
all, so the whole solve runs on one core with no warning. Pass `num_workers=7` (or
`min(7, cores - 2)`) in any such driver.

**Know which ogcore the OG side runs.** `uv sync` or `uv run` in the country repo silently
replaces a locally built ogcore with the lockfile's release. If the run depends on an
unreleased fix, check `import ogcore; print(ogcore.__version__, ogcore.__file__)` with the
registered interpreter before the run, and invoke it directly (`.venv/bin/python`, on Windows
`.venv\Scripts\python.exe`), never through `uv run`.

Both CLEWs runs must be **solved before you start** — the link consumes their
results, it does not run them. Solve them with `muiogo-run` first and confirm
each has results.

**A coupled run is a long computation:** a full OG transition solve for the reform, plus the
baseline when no solved one is given. This is an approval gate: propose the command and an
expected duration (from a previous run of this model on this machine, if there is one), and
launch it only after the user's explicit go.

## Reading the outcome

The run writes into `<workspace>/link-runs/<experiment>/`: `macro_table.csv` (the economy, base against
reform), `oglink_manifest.json` (every input, the settings used and which code ran),
`clews_inputs/` (what goes back to CLEWs) and the reform's OG output. When interpreting:

- **Say which channel produced the effect.** "Higher electricity prices reduce
  household consumption" is only meaningful with the transmission named — a TFP
  channel and a cost-push channel give different answers to the same price rise,
  by design.
- **Check it ran in parallel before judging convergence.** A single-threaded run looks
  like slow convergence in the log. The GE loop can also plateau: it has been seen to
  repeat an identical error vector for a dozen or more iterations before stepping down.
  Identical consecutive vectors are not by themselves a stall; judge convergence by
  whether the maximum error falls over a long window.
- **Check the channels did not skip.** A single-industry model silently skips the
  energy channels; if the macro effect is suspiciously near zero, verify
  `couplable` rather than reporting "no effect".
- **Direction matters.** A `clews->og` result is the economy responding to the
  energy system. An `og->clews` result is the energy system responding to the
  economy. Do not describe one as the other.
- The link ships `VALIDATION.md` and `STATUS.md` in its checkout — read them
  before making strong claims about what is validated.
- **Is this run still current?** Before reporting from an existing run folder, compare its
  date with the link's later fixes (its `STATUS.md`, any coordination notes, `git log` since
  the run) and with later runs on newer calibrations. A run that predates a channel fix, or
  that a newer run supersedes, is history: say so rather than reporting it as the answer.
- **Tabulate from the run's own outputs:** its `macro_table.csv` and manifest, not the
  `OUTPUT_BASELINE` / `OUTPUT_REFORM` layout `og-scenario-report` expects. For multi-industry
  consumption quote `p_tilde·C`, not raw `C`.

## Handing off

- Solving the CLEWs runs the link needs → `muiogo-run`.
- Building the CLEWs scenarios first → `muiogo-scenarios`.
- Interpreting the CLEWs half → `muiogo-analyze`.
- Building or checking an OG calibration → `og-country-calibration` (single-industry)
  and `og-multi-industry-calibration` (multi-industry); `og-run` to run either.
- An OG solve that will not converge → `og-solver-diagnosis`.
- Explaining what the linkage means conceptually → `muiogo-explain`.

## Platform

The same commands on macOS, Linux and Windows.

## Checklist

Copy this and work through it:

```
- [ ] `muiogo-ai link models` shows the OG model.
- [ ] couplable=1, and its qualifiers read. If couplable=0: find or build the multi-industry
      calibration (og-multi-industry-calibration), then register and check again.
- [ ] Both CLEWs runs solved and holding results. If not: muiogo-run, then check again.
- [ ] `muiogo-ai link baselines` shows a multi-industry baseline. If none: og-run solves the
      country's multi-industry example (propose it with its expected duration).
- [ ] Proposed to the user: command, expected duration. Launch only after the explicit go.
- [ ] Results read with the channel and direction named, and emit-only levers kept out
      of the macro headline.
```

## Approval gates

Propose, draft and prepare; the user decides (this repository's `AGENTS.md`). Registering a
model and inspecting experiments and channels is free. Stop and ask before launching any coupled
run or any OG solve (propose the command and the expected duration), and before pushing, opening
a PR, merging or deleting anything.
