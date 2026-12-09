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
    a = ap.parse_args(argv)

    if a.cmd == "new":
        CaseConfig().save(a.path)
        print(f"wrote {a.path}")
        return 0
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
