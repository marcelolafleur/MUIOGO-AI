"""`muiogo-ai link`: run the OG-CLEWS link by naming things, never by typing paths.

    muiogo-ai link baselines                      solved OG baselines this installation can couple to
    muiogo-ai link run coupled --case <case> --base <run> --reform <run>

Everything is found from this installation's manifest: the link's own command, the two solved
CLEWs runs (by case and run name), and a solved OG baseline for the country (the newest
multi-industry one: the country's official example output, or a MUIOGO OG run). Results go to
<workspace>/link-runs. Anything can still be given explicitly (--og-baseline PATH, --out PATH).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from . import workspace

SOLVED = ("model_params.pkl", "SS/SS_vars.pkl", "TPI/TPI_vars.pkl")

# Run with the link's own interpreter (it has numpy; this client does not): the number of
# industries in each saved steady state, 0 where it cannot be read.
_INDUSTRIES = """import pickle, sys
for path in sys.argv[1:]:
    try:
        with open(path, "rb") as fh:
            y = pickle.load(fh).get("Y_m")
        print(int(y.shape[-1]) if getattr(y, "ndim", 0) else 1)
    except Exception:
        print(0)
"""


class LinkError(RuntimeError):
    """Something the user can fix; the message says what."""


def _link_dir(world):
    path = (world.data.get("ogclews_link") or {}).get("path")
    if not path or not Path(path).is_dir():
        raise LinkError(f"{world.describe()} has no OG-CLEWS link installed. "
                        "Run the installer again without --no-link.")
    return Path(path)


def _link_command(link):
    for name in ("oglink", "ogclews-link"):
        for rel in (f"Scripts/{name}.exe", f"bin/{name}"):
            cand = link / ".venv" / rel
            if cand.exists():
                return cand
    raise LinkError(f"the link at {link} has no environment; run the installer again to repair it")


def _models(world):
    return [m for m in (world.data.get("og_models") or []) if m.get("path")]


def pick_model(world, wanted=None):
    """The OG model to couple: the one named (og-phl, PHL, phl), or the only one installed."""
    models = _models(world)
    if wanted:
        key = wanted.lower()
        key = key if key.startswith("og-") else f"og-{key}"
        for m in models:
            if m.get("key") == key:
                return m
        raise LinkError(f"no OG model {wanted!r} here; installed: "
                        f"{', '.join(m.get('key', '?') for m in models) or 'none'}")
    if len(models) == 1:
        return models[0]
    if not models:
        raise LinkError("no OG country model is installed here; install one with the installer's --country")
    raise LinkError("several OG models are installed; say which with --country: "
                    + ", ".join(m.get("key", "?") for m in models))


def _country_id(model):
    return model.get("key", "og-").split("-", 1)[-1].upper()


def _solved(folder):
    return all((folder / rel).is_file() for rel in SOLVED)


def find_baselines(world, model):
    """Solved OG baseline runs for `model`, best first: multi-industry before single-industry,
    then the newest. Each is {path, industries, when, source}."""
    found = []
    for out in sorted(Path(model["path"]).glob("examples/*/OUTPUT_BASELINE")):
        if _solved(out):
            found.append({"path": out, "source": f"the country's example ({out.parent.name})"})
    runs = Path(world.data["workspace"]) / "og-runs" / Path(model["path"]).name
    for out in sorted(runs.glob("**/OUTPUT_BASELINE")):      # the user's scenarios (og-run skill)
        if _solved(out):
            found.append({"path": out, "source": f"your scenario {out.parent.relative_to(runs)}",
                          "scenario": True})
    cases = Path(world.og_state_dir) / "cases" / _country_id(model)
    for run in sorted(cases.glob("*/res/*")):
        meta = run / "run_meta.json"
        if not (meta.is_file() and _solved(run)):
            continue
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        country = info.get("country") or {}
        if (info.get("run_type") == "baseline" and info.get("status") == "completed"
                and country.get("package_name") in (None, model.get("package"))):
            found.append({"path": run, "source": f"MUIOGO OG run {run.parent.parent.name}/{run.name}"})
    if not found:
        return []
    link_py = workspace.venv_python(_link_dir(world))
    counts = []
    if link_py:
        r = subprocess.run([str(link_py), "-I", "-c", _INDUSTRIES,
                            *[str(f["path"] / "SS" / "SS_vars.pkl") for f in found]],
                           capture_output=True, text=True)
        counts = [int(x) for x in r.stdout.split()] if r.returncode == 0 else []
    for i, f in enumerate(found):
        f["industries"] = counts[i] if i < len(counts) else 0
        f["when"] = (f["path"] / "TPI" / "TPI_vars.pkl").stat().st_mtime
    # The official baselines (the country's example output, MUIOGO's baseline runs) come first:
    # a scenario may have changed the baseline itself, so it is used only when named.
    return sorted(found, key=lambda f: (not f.get("scenario"), f["industries"] > 1, f["when"]),
                  reverse=True)


def _describe(f):
    import datetime
    kind = (f"{f['industries']} industries" if f["industries"] > 1 else
            "single-industry" if f["industries"] == 1 else "industries unknown")
    when = datetime.datetime.fromtimestamp(f["when"]).strftime("%Y-%m-%d %H:%M")
    return f"{kind}, solved {when}, {f['source']}\n      {f['path']}"


def cmd_baselines(args, world):
    model = pick_model(world, args.country)
    found = find_baselines(world, model)
    if not found:
        print(f"No solved OG baseline for {model['key']} yet.")
        print("Solve the country's multi-industry example first (the og-run skill), then run this again.")
        return 1
    print(f"Solved OG baselines for {model['key']}, best first:")
    for f in found:
        print(f"  - {_describe(f)}")
    if any(f.get("scenario") for f in found):
        print("`link run` uses the first official one; a scenario's baseline only when named with "
              "--og-baseline <folder>.")
    return 0


def _run_dir(world, case, run):
    case_dir = Path(world.data_storage) / case
    if not (case_dir / "genData.json").is_file():
        cases = sorted(p.name for p in Path(world.data_storage).iterdir() if (p / "genData.json").is_file())
        raise LinkError(f"no case {case!r} here; cases: {', '.join(cases) or 'none'}")
    run_dir = case_dir / "res" / run
    if not (run_dir / "csv").is_dir():
        solved = sorted(p.name for p in (case_dir / "res").glob("*") if (p / "csv").is_dir())
        raise LinkError(f"run {run!r} of {case} has no results yet (solve it first); "
                        f"solved runs: {', '.join(solved) or 'none'}")
    return run_dir


def cmd_run(args, world):
    link = _link_dir(world)
    command = _link_command(link)
    model = pick_model(world, args.country)
    base = _run_dir(world, args.case, args.base)
    reform = _run_dir(world, args.case, args.reform)
    if args.og_baseline == "none":
        baseline = None
    elif args.og_baseline:
        baseline = Path(args.og_baseline).expanduser().resolve()
        if not _solved(baseline):
            raise LinkError(f"{baseline} is not a solved OG baseline run (needs {', '.join(SOLVED)})")
    else:
        found = find_baselines(world, model)
        official = [f for f in found if not f.get("scenario")]
        if not official:
            mine = "".join(f"\n  --og-baseline {f['path']}" for f in found)
            raise LinkError(
                f"no solved official OG baseline for {model['key']} yet. Solve the country's "
                "multi-industry example first (the og-run skill)"
                + (f", or use one of your scenarios' baselines by naming it:{mine}" if mine else "")
                + ". Or pass --og-baseline none to let the link build one from the country's files "
                "(slower, and it replaces the country's population).")
        best = official[0]
        if best["industries"] == 1:
            multi = [f for f in found if f.get("scenario") and f["industries"] > 1]
            print("note: the official baseline is single-industry, so the energy channels will skip."
                  + (f" A multi-industry scenario of yours can be named instead: --og-baseline {multi[0]['path']}"
                     if multi else " Solve the country's multi-industry example for them (og-run)."),
                  file=sys.stderr)
        baseline = best["path"]
    out = Path(args.out).expanduser().resolve() if args.out else Path(world.data["workspace"]) / "link-runs"
    cmd = [str(command), "run", args.experiment, "--country", model["key"],
           "--clews-base", str(base / "csv"), "--clews-reform", str(reform / "csv"),
           "--clews-run", str(reform), "--out", str(out)]
    if baseline:
        cmd += ["--og-baseline", str(baseline)]
    if args.workers:
        cmd += ["--workers", str(args.workers)]
    cmd += list(args.extra or [])
    print(f"link run: {args.experiment} for {model['key']}")
    print(f"  CLEWs base   : {args.case} / {args.base}")
    print(f"  CLEWs reform : {args.case} / {args.reform}")
    print(f"  OG baseline  : {baseline or 'built by the link from the country files'}")
    print(f"  results      : {out / args.experiment}", flush=True)
    env = dict(os.environ)
    if world.og_state_dir:
        env["MUIOGO_OG_DATA_DIR"] = str(world.og_state_dir)     # this installation's models, only
    return subprocess.call(cmd, cwd=str(link), env=env)


def cmd_passthrough(args, world):
    """`link models | list | channels`: the link's own command, run where it belongs."""
    link = _link_dir(world)
    sub = {"models": ["models", "list"], "list": ["list"], "channels": ["channels"]}[args.link_command]
    env = dict(os.environ)
    if world.og_state_dir:
        env["MUIOGO_OG_DATA_DIR"] = str(world.og_state_dir)
    return subprocess.call([str(_link_command(link)), *sub], cwd=str(link), env=env)


def add_parser(sub):
    p = sub.add_parser("link", help="the OG-CLEWS link by name: link models | list | channels | baselines | run")
    lsub = p.add_subparsers(dest="link_command", required=True)
    for name, text in (("models", "the OG models the link can use, and whether each can couple on energy"),
                       ("list", "the link's named experiments"),
                       ("channels", "the link's transmission channels and their direction")):
        lsub.add_parser(name, help=text).set_defaults(func=_entry(cmd_passthrough))
    q = lsub.add_parser("baselines", help="solved OG baselines this installation can couple to")
    q.add_argument("--country", help="OG model (og-phl or PHL); default: the only one installed")
    q.set_defaults(func=_entry(cmd_baselines))
    q = lsub.add_parser("run", help="run a link experiment on two solved CLEWs runs")
    q.add_argument("experiment", help="e.g. coupled, health, energy_price (see the link's `list`)")
    q.add_argument("--case", required=True, help="the CLEWs case")
    q.add_argument("--base", required=True, help="the solved base run")
    q.add_argument("--reform", required=True, help="the solved reform run")
    q.add_argument("--country", help="OG model (og-phl or PHL); default: the only one installed")
    q.add_argument("--og-baseline", help="a solved OG baseline folder, or 'none'; default: the best one found")
    q.add_argument("--out", help="where results go (default: <workspace>/link-runs)")
    q.add_argument("--workers", type=int, help="OG solver worker processes (the link's default otherwise)")
    q.add_argument("extra", nargs="*", help="anything after -- goes to the link unchanged")
    q.set_defaults(func=_entry(cmd_run))


def _entry(fn):
    def run(args):
        from .cli import _world
        try:
            return fn(args, _world(args))
        except LinkError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    return run
