"""Command line interface: diegen generate|check|new."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import CaseConfig
from .generate import CaseError, write_case
from .plan import core_hours, make_plan


def _report(cfg: CaseConfig) -> int:
    plan = make_plan(cfg)
    ps = plan.powder
    print(f"case            : {cfg.case_name}")
    print(f"particles       : {ps.n_particles:,} in {len(ps.classes)} size class(es)")
    print(f"expected mass   : {ps.expected_mass*1e6:.2f} mg (target {cfg.powder.target_mass_mg:g} mg)")
    print(f"d10/d50/d90 vol : {ps.d10_v*1e6:.1f}/{ps.d50_v*1e6:.1f}/{ps.d90_v*1e6:.1f} um")
    print(f"dt              : {plan.dt:.3e} s   skin {plan.skin:.3e} m")
    print(f"fill region     : r = {plan.fill_radius*1e3:.2f} mm, z = {plan.fill_z_lo*1e3:.2f}-{plan.fill_z_hi*1e3:.2f} mm")
    print(f"bed height est. : {plan.bed_height_est*1e3:.2f} mm")
    if plan.z_final is not None:
        print(f"punch end z     : {plan.z_final*1e3:.3f} mm")
    print(f"cost estimate   : ~{core_hours(plan):.1f} core-hours (very rough)")
    for w in plan.warnings:
        print(f"WARNING: {w}")
    for e in plan.errors:
        print(f"ERROR:   {e}")
    return 1 if plan.errors else 0


def _sweep(a) -> int:
    from . import localcfg
    from .sweep import expand, load_sweep, write_study
    spec = load_sweep(a.sweep)
    if a.check:
        cases = expand(spec)
    else:
        out = Path(a.out or Path("studies") / spec["name"])
        try:
            cases = write_study(spec, out, overwrite=a.force, local=localcfg.load())
        except FileExistsError as e:
            print(e, file=sys.stderr)
            return 1
    bad = [c for c in cases if c.error]
    total = sum(core_hours(c.plan) for c in cases if c.plan is not None and not c.error)
    w = max([len(c.name) for c in cases] + [4])
    print(f"{'case':{w}s}  particles  classes   span    D32[um]  status")
    for c in cases:
        if c.plan is not None and not c.error:
            ps = c.plan.powder
            print(f"{c.name:{w}s}  {ps.n_particles:9,d}  {len(ps.classes):7d}  {ps.desc.span:6.3f}  "
                  f"{ps.desc.D32*1e6:8.2f}  ok" + (f" ({len(c.plan.warnings)} warnings)" if c.plan.warnings else ""))
        else:
            print(f"{c.name:{w}s}  ERROR: {c.error}")
    print(f"\n{len(cases) - len(bad)} case(s) ok, {len(bad)} with errors; ~{total:.1f} core-hours (rough)")
    if not a.check:
        print(f"wrote {out}/  (manifest.csv, run_all.sh)")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="diegen", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="write a LIGGGHTS case directory from a YAML config")
    g.add_argument("config")
    g.add_argument("-o", "--out", help="output directory (default: cases/<case_name>)")
    g.add_argument("-f", "--force", action="store_true", help="overwrite a non-empty output directory")
    c = sub.add_parser("check", help="print derived quantities, warnings and errors")
    c.add_argument("config")
    n = sub.add_parser("new", help="write a default config to start from")
    n.add_argument("path")
    sw = sub.add_parser("sweep", help="generate a study (many cases) from a sweep YAML")
    sw.add_argument("sweep")
    sw.add_argument("-o", "--out", help="output directory (default: studies/<name>)")
    sw.add_argument("-f", "--force", action="store_true", help="write into a non-empty directory")
    sw.add_argument("--check", action="store_true", help="only list the cases, write nothing")
    po = sub.add_parser("post", help="post-process a study or case directory")
    po.add_argument("path", help="study directory (with manifest.csv) or a single case directory")
    po.add_argument("--rc-ref", default=None,
                    help="reference cases for relative compressibility, e.g. 'powder.size.kind=mono'")
    po.add_argument("--rc-by", default=None,
                    help="comma-separated manifest columns that pair a case with its reference")
    po.add_argument("--rc-x", default=None, help="manifest column for the x axis of the RC map")
    po.add_argument("--rd", default="0.45:0.95:0.005", help="relative-density grid lo:hi:step")
    po.add_argument("--contacts", action="store_true", help="also analyse contact snapshots (force chains)")
    po.add_argument("--chain-angle", type=float, default=45.0, help="force-chain alignment angle [deg]")
    a = ap.parse_args(argv)

    if a.cmd == "new":
        CaseConfig().save(a.path)
        print(f"wrote {a.path}")
        return 0
    if a.cmd == "sweep":
        return _sweep(a)
    if a.cmd == "post":
        from .post.report import run_post
        return run_post(a)
    cfg = CaseConfig.load(a.config)
    if a.cmd == "check":
        return _report(cfg)
    out = Path(a.out or Path("cases") / cfg.case_name)
    try:
        write_case(cfg, out, overwrite=a.force)
    except (CaseError, FileExistsError) as e:
        print(e, file=sys.stderr)
        return 1
    _report(cfg)
    print(f"\nwrote {out}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
