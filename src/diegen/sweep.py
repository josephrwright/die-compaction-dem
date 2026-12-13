"""Parameter sweeps: one YAML file -> many case directories, a manifest and a run script.

Sweep file (paths relative to the sweep file)::

    name: which_mean
    base: ../configs/reference_normal_300mg.yaml   # or an inline mapping
    set:                                           # overrides applied to every case
      compaction.end.kind: max_pressure
      compaction.end.value: 2.0e6
    cases:                                         # optional named variants
      - name: mono
        set: {powder.size.kind: mono}
      - name: lognormal
        set: {powder.size.kind: lognormal, powder.size.match.span: 1.0}
    grid:                                          # cartesian product, combined with each case
      powder.size.match.location: [mean_n, D32, D43]
    replicates: 3                                  # independent packings (different seeds)
    case_name: "{case}_{location}_r{rep}"          # optional; {last.path.part}, {case}, {rep}

Every case is fully specified by its own case.yaml, so the study can be re-run or
regenerated from the directory alone.
"""
from __future__ import annotations

import copy
import csv
import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .config import CaseConfig
from .generate import write_case
from .plan import core_hours, make_plan

SEED_STRIDE = 1_000_003      # replicate k uses fill.seed + k * stride (primes are found from there)
DESCRIPTORS = ["mean_n", "D32", "D43", "d10_v", "d50_v", "d90_v", "span", "cv_n", "skew_n", "kurt_n", "d_min", "d_max"]


@dataclass
class SweepCase:
    name: str
    case: str                     # named variant ("" if none)
    rep: int
    params: Dict[str, Any]        # every dotted override applied (set + case + grid)
    cfg: Optional[CaseConfig] = None
    error: str = ""
    plan: Any = None
    extra: Dict[str, Any] = field(default_factory=dict)


def set_path(d: dict, path: str, value):
    keys = path.split(".")
    cur = d
    for k in keys[:-1]:
        if k not in cur or not isinstance(cur[k], dict):
            if k not in cur:
                raise KeyError(f"unknown config path '{path}' (no '{k}')")
            cur[k] = {} if cur[k] is None else cur[k]
        cur = cur[k]
    if keys[-1] not in cur:
        raise KeyError(f"unknown config path '{path}' (no '{keys[-1]}')")
    cur[keys[-1]] = value


def get_path(d: dict, path: str):
    cur = d
    for k in path.split("."):
        cur = cur[k]
    return cur


def _slug(v) -> str:
    if isinstance(v, float):
        v = f"{v:g}"
    return re.sub(r"[^A-Za-z0-9._+-]+", "-", str(v)).strip("-")


def _name(template: Optional[str], case: str, rep: int, grid_vals: Dict[str, Any], n_reps: int) -> str:
    if template:
        def sub(m):
            key = m.group(1)
            if key == "case":
                return _slug(case)
            if key == "rep":
                return str(rep)
            for k, v in grid_vals.items():
                if key in (k, k.split(".")[-1]):
                    return _slug(v)
            raise KeyError(f"case_name placeholder {{{key}}} matches no grid key")
        return re.sub(r"\{([^}]+)\}", sub, template)
    parts = [_slug(case)] if case else []
    parts += [f"{k.split('.')[-1]}-{_slug(v)}" for k, v in grid_vals.items()]
    if n_reps > 1:
        parts.append(f"r{rep}")
    return "_".join(p for p in parts if p) or "case"


def load_sweep(path: str | Path) -> dict:
    path = Path(path)
    spec = yaml.safe_load(path.read_text()) or {}
    unknown = set(spec) - {"name", "base", "set", "cases", "grid", "replicates", "case_name", "description"}
    if unknown:
        raise KeyError(f"sweep file: unknown key(s) {sorted(unknown)}")
    base = spec.get("base")
    if isinstance(base, str):
        bp = (path.parent / base).resolve()
        spec["_base_dict"] = CaseConfig.load(bp).to_dict()
        spec["_base_path"] = str(bp)
    else:
        spec["_base_dict"] = CaseConfig.from_dict(base or {}).to_dict()
    spec.setdefault("name", path.stem)
    return spec


def expand(spec: dict) -> List[SweepCase]:
    """All cases of a sweep. A variant may be the monosized equivalent of another:
    ``equivalent: {of: <variant>, by: <descriptor>}`` gives it a single size equal to that
    descriptor (mean_n, D32, D43, d50_v, ...) of the other variant's resolved distribution,
    for the same grid point and replicate."""
    from .psd import LOCATIONS
    grid = spec.get("grid") or {}
    keys = list(grid)
    combos = list(itertools.product(*[grid[k] if isinstance(grid[k], list) else [grid[k]] for k in keys])) or [()]
    variants = spec.get("cases") or [{"name": "", "set": {}}]
    names = [v.get("name", "") for v in variants]
    for v in variants:
        bad = set(v) - {"name", "set", "equivalent"}
        if bad:
            raise KeyError(f"sweep case '{v.get('name')}': unknown key(s) {sorted(bad)}")
        eq = v.get("equivalent")
        if eq:
            if eq.get("of") not in names or eq.get("of") == v.get("name"):
                raise ValueError(f"case '{v.get('name')}': equivalent.of must name another case")
            if eq.get("by") not in LOCATIONS:
                raise ValueError(f"case '{v.get('name')}': equivalent.by must be one of {LOCATIONS}")
    order = sorted(range(len(variants)), key=lambda i: bool(variants[i].get("equivalent")))
    reps = int(spec.get("replicates", 1))
    out: List[SweepCase] = []
    seen = set()
    for combo in combos:
        gvals = dict(zip(keys, combo))
        for rep in range(1, reps + 1):
            built: Dict[str, SweepCase] = {}
            for i in order:
                var = variants[i]
                vname = var.get("name", "")
                d = copy.deepcopy(spec["_base_dict"])
                params: Dict[str, Any] = {}
                for src in (spec.get("set") or {}, var.get("set") or {}, gvals):
                    for k, v in src.items():
                        set_path(d, k, v)
                        params[k] = v
                seed0 = get_path(d, "fill.seed")
                set_path(d, "fill.seed", int(seed0) + (rep - 1) * SEED_STRIDE)
                name = _name(spec.get("case_name"), vname, rep, gvals, reps)
                if name in seen:
                    raise ValueError(f"duplicate case name '{name}': add {{rep}} or more keys to case_name")
                seen.add(name)
                d["case_name"] = name
                sc = SweepCase(name=name, case=vname, rep=rep, params=params)
                eq = var.get("equivalent")
                try:
                    if eq:
                        ref = built[eq["of"]]
                        if ref.error or ref.plan is None:
                            raise ValueError(f"reference case '{ref.name}' has errors")
                        dia = ref.plan.powder.desc.get(eq["by"])
                        d["powder"]["size"] = CaseConfig.from_dict({"powder": {"size": {"kind": "mono", "d50": dia}}}).to_dict()["powder"]["size"]
                        params["equivalent_of"] = ref.case
                        params["equivalent_by"] = eq["by"]
                        params["powder.size.d50"] = dia
                    sc.cfg = CaseConfig.from_dict(d)
                    sc.plan = make_plan(sc.cfg)
                    if sc.plan.errors:
                        sc.error = "; ".join(sc.plan.errors)
                except (ValueError, KeyError, TypeError) as e:
                    sc.error = str(e)
                built[vname] = sc
            out.extend(built[variants[i].get("name", "")] for i in range(len(variants)))
    return out


def _manifest_rows(cases: List[SweepCase], keys: List[str]):
    rows = []
    for c in cases:
        r = {"case": c.name, "variant": c.case, "rep": c.rep,
             "seed": c.cfg.fill.seed if c.cfg else "", "status": "error" if c.error else "ok", "error": c.error}
        for k in keys:
            v = c.params.get(k, "")
            r[k] = v
        if c.plan is not None:
            ps = c.plan.powder
            r.update({"n_particles": ps.n_particles, "n_classes": len(ps.classes),
                      "mass_mg": round(ps.expected_mass * 1e6, 4), "dt": c.plan.dt,
                      "core_hours_est": round(core_hours(c.plan), 3), "n_warnings": len(c.plan.warnings)})
            for name, val in ps.desc.as_dict().items():
                if name in DESCRIPTORS:
                    r[name] = val
        rows.append(r)
    return rows


RUN_ALL = r"""#!/usr/bin/env bash
# Run every case of study '{name}'. Cases that finished (DONE file) are skipped.
#   ./run_all.sh            one case at a time
#   ./run_all.sh -j 4       four cases at once (each with $MPI_RANKS MPI ranks)
# LIGGGHTS executable and ranks default to the values in local.cfg when the study was generated;
# override with environment variables, e.g.  LIGGGHTS=lmp_auto MPI_RANKS=4 ./run_all.sh
set -euo pipefail
cd "$(dirname "$0")"
LIGGGHTS="${{LIGGGHTS:-{lmp}}}"
MPI_RANKS="${{MPI_RANKS:-{ranks}}}"
JOBS=1
while getopts "j:" opt; do case $opt in j) JOBS="$OPTARG";; *) exit 1;; esac; done

run_case() {{
  local dir="$1"
  [ -f "$dir/DONE" ] && {{ echo "skip  $dir"; return 0; }}
  local launch=("$LIGGGHTS")
  [ "$MPI_RANKS" -gt 1 ] && launch=(mpirun -np "$MPI_RANKS" "$LIGGGHTS")
  echo "start $dir"
  ( cd "$dir" \
    && "${{launch[@]}}" -in in.powder_fill_die -log log.fill > /dev/null 2>&1 \
    && "${{launch[@]}}" -in in.compact_die -log log.compact > /dev/null 2>&1 \
    && date > DONE ) && echo "done  $dir" || echo "FAIL  $dir (see $dir/log.*)"
}}
export -f run_case
export LIGGGHTS MPI_RANKS
grep -v '^#' cases.txt | xargs -P "$JOBS" -I{{}} bash -c 'run_case "$@"' _ {{}}
"""


def write_study(spec: dict, out_dir: str | Path, overwrite: bool = False, local: Optional[dict] = None):
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()) and not overwrite:
        raise FileExistsError(f"{out} is not empty (use --force)")
    out.mkdir(parents=True, exist_ok=True)
    cases = expand(spec)
    keys = list(dict.fromkeys(k for c in cases for k in c.params))
    ok = [c for c in cases if not c.error]
    for c in ok:
        write_case(c.cfg, out / c.name, overwrite=True)
    rows = _manifest_rows(cases, keys)
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(out / "manifest.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    clean = {k: v for k, v in spec.items() if not k.startswith("_")}
    if "_base_path" in spec:
        clean["base_resolved"] = spec["_base_path"]
    (out / "study.yaml").write_text(yaml.safe_dump(clean, sort_keys=False))
    (out / "cases.txt").write_text("# case directories, one per line (run_all.sh reads this)\n"
                                   + "".join(f"{c.name}\n" for c in ok))
    local = local or {}
    script = out / "run_all.sh"
    script.write_text(RUN_ALL.format(name=spec.get("name", ""), lmp=local.get("LIGGGHTS") or "lmp",
                                     ranks=local.get("MPI_RANKS") or "1"))
    script.chmod(0o755)
    return cases
