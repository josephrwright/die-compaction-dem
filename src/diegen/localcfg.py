"""Per-computer settings in local.cfg (git-ignored), with defaults in local.cfg.example.

Format: KEY=value lines, '#' comment lines, blank lines. Values are taken
literally (no quotes needed). An empty value means "use the default".

    python -m diegen.localcfg            print the effective settings
    python -m diegen.localcfg --sync     create local.cfg / append new keys from the example
"""
from __future__ import annotations

import argparse
import datetime as _dt
import re
import shutil
from pathlib import Path
from typing import Dict, List

EXAMPLE = "local.cfg.example"
LOCAL = "local.cfg"
_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def parse(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if _KEY.match(key):
            out[key] = val
    return out


def ensure(root: Path | None = None) -> Path:
    root = Path(root or repo_root())
    local, example = root / LOCAL, root / EXAMPLE
    if not local.exists() and example.exists():
        shutil.copyfile(example, local)
    return local


def sync(root: Path | None = None) -> List[str]:
    """Create local.cfg if missing, then append keys that exist only in the example."""
    root = Path(root or repo_root())
    local = ensure(root)
    example = root / EXAMPLE
    if not example.exists():
        return []
    have = parse(local.read_text()) if local.exists() else {}
    defaults = parse(example.read_text())
    missing = [k for k in defaults if k not in have]
    if missing:
        text = local.read_text()
        if text and not text.endswith("\n"):
            text += "\n"
        text += f"\n# Added by update on {_dt.date.today()} (see local.cfg.example for details)\n"
        text += "".join(f"{k}={defaults[k]}\n" for k in missing)
        local.write_text(text)
    return missing


def load(root: Path | None = None) -> Dict[str, str]:
    """Effective settings: example defaults overlaid with non-empty local values."""
    root = Path(root or repo_root())
    vals = parse((root / EXAMPLE).read_text()) if (root / EXAMPLE).exists() else {}
    if (root / LOCAL).exists():
        vals.update({k: v for k, v in parse((root / LOCAL).read_text()).items() if v != "" or k not in vals})
    return vals


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sync", action="store_true", help="create local.cfg / append new keys")
    ap.add_argument("--root", default=None)
    a = ap.parse_args(argv)
    if a.sync:
        added = sync(a.root)
        if added:
            print("New settings added to local.cfg: " + ", ".join(added))
        return 0
    for k, v in load(a.root).items():
        print(f"{k}={v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
