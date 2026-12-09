"""Triangulated die and punch meshes (ASCII STL), plus a reader for existing STLs.

Die: open cylinder (wall) + flat bottom punch at z = 0, normals pointing out of
the cavity, as in the original meshes/die.stl. Punch: flat disk at z = 0 with
its normal facing -z; LIGGGHTS moves it into place with the ``move`` keyword.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import List, Sequence, Tuple

Vec = Tuple[float, float, float]
Tri = Tuple[Vec, Vec, Vec]


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def normal(t: Tri) -> Vec:
    n = _cross(_sub(t[1], t[0]), _sub(t[2], t[0]))
    L = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
    return (n[0] / L, n[1] / L, n[2] / L)


def _ring(r: float, z: float, n: int) -> List[Vec]:
    return [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z) for i in range(n)]


def disk(radius: float, z: float, n_theta: int, dr_max: float, facing: int) -> List[Tri]:
    """Flat disk of triangles. facing = -1 -> normals along -z, +1 -> +z."""
    n_r = max(1, math.ceil(radius / dr_max))
    radii = [radius * (i + 1) / n_r for i in range(n_r)]
    tris: List[Tri] = []
    c = (0.0, 0.0, z)
    inner = _ring(radii[0], z, n_theta)
    for i in range(n_theta):
        a, b = inner[i], inner[(i + 1) % n_theta]
        tris.append((c, a, b))
    for r0, r1 in zip(radii, radii[1:]):
        p0, p1 = _ring(r0, z, n_theta), _ring(r1, z, n_theta)
        for i in range(n_theta):
            j = (i + 1) % n_theta
            tris.append((p0[i], p1[i], p1[j]))
            tris.append((p0[i], p1[j], p0[j]))
    # triangles above are counter-clockwise seen from +z (normal +z)
    if facing < 0:
        tris = [(t[0], t[2], t[1]) for t in tris]
    return tris


def cylinder_wall(radius: float, height: float, n_theta: int, dz_max: float) -> List[Tri]:
    """Open cylinder wall from z = 0 to height, normals pointing radially outward."""
    n_z = max(1, math.ceil(height / dz_max))
    zs = [height * k / n_z for k in range(n_z + 1)]
    tris: List[Tri] = []
    for z0, z1 in zip(zs, zs[1:]):
        lo, hi = _ring(radius, z0, n_theta), _ring(radius, z1, n_theta)
        for i in range(n_theta):
            j = (i + 1) % n_theta
            tris.append((lo[i], lo[j], hi[j]))
            tris.append((lo[i], hi[j], hi[i]))
    return tris


def die_mesh(radius: float, height: float, n_theta: int = 48, dz_max: float = 0.002,
             dr_max: float = 0.0025) -> List[Tri]:
    return cylinder_wall(radius, height, n_theta, dz_max) + disk(radius, 0.0, n_theta, dr_max, facing=-1)


def punch_mesh(radius: float, n_theta: int = 48, dr_max: float = 0.0025) -> List[Tri]:
    return disk(radius, 0.0, n_theta, dr_max, facing=-1)


def stl_text(tris: Sequence[Tri], name: str) -> str:
    out = [f"solid {name}"]
    for t in tris:
        n = normal(t)
        out.append(f" facet normal {n[0]:.6e} {n[1]:.6e} {n[2]:.6e}")
        out.append("  outer loop")
        for v in t:
            out.append(f"   vertex {v[0]:.8e} {v[1]:.8e} {v[2]:.8e}")
        out.append("  endloop")
        out.append(" endfacet")
    out.append(f"endsolid {name}")
    return "\n".join(out) + "\n"


def write_stl(path: str | Path, tris: Sequence[Tri], name: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(stl_text(tris, name))


_VERTEX = re.compile(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)")


def read_ascii_stl(path: str | Path) -> List[Tri]:
    """Read an ASCII STL (the format LIGGGHTS reads)."""
    vs = [tuple(map(float, m)) for m in _VERTEX.findall(Path(path).read_text())]
    if not vs or len(vs) % 3:
        raise ValueError(f"{path}: not a readable ASCII STL")
    return [(vs[i], vs[i + 1], vs[i + 2]) for i in range(0, len(vs), 3)]


def bounds(tris: Sequence[Tri]):
    xs = [v[0] for t in tris for v in t]
    ys = [v[1] for t in tris for v in t]
    zs = [v[2] for t in tris for v in t]
    rs = [math.hypot(v[0], v[1]) for t in tris for v in t]
    return {"xmin": min(xs), "xmax": max(xs), "ymin": min(ys), "ymax": max(ys),
            "zmin": min(zs), "zmax": max(zs), "rmax": max(rs)}


def max_aspect_ratio(tris: Sequence[Tri]) -> float:
    """Longest edge / shortest altitude-ish measure; LIGGGHTS warns on very skewed facets."""
    worst = 0.0
    for t in tris:
        e = [math.dist(t[i], t[(i + 1) % 3]) for i in range(3)]
        area = 0.5 * math.sqrt(sum(c * c for c in _cross(_sub(t[1], t[0]), _sub(t[2], t[0]))))
        if area > 0:
            worst = max(worst, max(e) ** 2 / (2 * area))
    return worst
