"""Particle size distributions -> discrete size classes for LIGGGHTS.

Every distribution is reduced to a list of size classes, each with a diameter,
a number fraction and a mass (= volume, single density) fraction. LIGGGHTS'
``particledistribution/discrete`` is *mass-based*, so the generator writes the
mass fractions with ``particledistribution/discrete/massbased``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List

from .config import PowderConfig, SizeConfig


@dataclass
class SizeClass:
    diameter: float          # [m]
    number_fraction: float
    mass_fraction: float

    @property
    def radius(self) -> float:
        return 0.5 * self.diameter

    @property
    def volume(self) -> float:
        return math.pi / 6.0 * self.diameter ** 3


@dataclass
class PowderSummary:
    classes: List[SizeClass]
    density: float
    target_mass: float           # [kg]
    n_particles: int
    expected_mass: float         # [kg], N * mean particle mass
    solid_volume: float          # [m^3], expected
    d_min: float
    d_max: float
    d10_v: float
    d50_v: float
    d90_v: float
    d_mean_n: float              # number-mean diameter

    @property
    def r_min(self) -> float:
        return 0.5 * self.d_min

    @property
    def r_max(self) -> float:
        return 0.5 * self.d_max

    @property
    def span(self) -> float:
        return (self.d90_v - self.d10_v) / self.d50_v

    @property
    def expected_counts(self) -> List[float]:
        return [self.n_particles * c.number_fraction for c in self.classes]


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _from_weights(diams: List[float], weights: List[float], basis: str) -> List[SizeClass]:
    if len(diams) != len(weights) or not diams:
        raise ValueError("size classes: diameters and fractions must be non-empty and the same length")
    if any(d <= 0 for d in diams):
        raise ValueError("size classes: all diameters must be > 0")
    if any(w < 0 for w in weights) or sum(weights) <= 0:
        raise ValueError("size classes: fractions must be >= 0 and not all zero")
    if basis == "number":
        n = list(weights)
        m = [w * d ** 3 for w, d in zip(weights, diams)]
    elif basis in ("volume", "mass"):
        m = list(weights)
        n = [w / d ** 3 for w, d in zip(weights, diams)]
    else:
        raise ValueError(f"size basis must be 'number' or 'volume', got {basis!r}")
    sn, sm = sum(n), sum(m)
    classes = [SizeClass(d, ni / sn, mi / sm) for d, ni, mi in zip(diams, n, m) if ni > 0]
    classes.sort(key=lambda c: -c.diameter)  # coarse -> fine, like the original script
    return classes


def size_classes(cfg: SizeConfig) -> List[SizeClass]:
    kind = cfg.kind.lower()
    if kind == "mono":
        return [SizeClass(cfg.d50, 1.0, 1.0)]

    if kind == "bins":
        return _from_weights([b.diameter for b in cfg.bins], [b.fraction for b in cfg.bins], cfg.basis)

    nb = int(cfg.n_bins)
    if nb < 1:
        raise ValueError("n_bins must be >= 1")

    if kind == "normal":
        if cfg.sigma <= 0:
            return [SizeClass(cfg.d50, 1.0, 1.0)]
        lo = max(cfg.d50 - cfg.n_sigma * cfg.sigma, 0.05 * cfg.d50)
        hi = cfg.d50 + cfg.n_sigma * cfg.sigma
        edges = [lo + (hi - lo) * i / nb for i in range(nb + 1)]
        mids = [0.5 * (a + b) for a, b in zip(edges, edges[1:])]
        w = [_norm_cdf((b - cfg.d50) / cfg.sigma) - _norm_cdf((a - cfg.d50) / cfg.sigma)
             for a, b in zip(edges, edges[1:])]
        return _from_weights(mids, w, cfg.basis)

    if kind == "lognormal":
        if cfg.sigma_g <= 1.0:
            return [SizeClass(cfg.d50, 1.0, 1.0)]
        mu, s = math.log(cfg.d50), math.log(cfg.sigma_g)
        lo, hi = mu - cfg.n_sigma * s, mu + cfg.n_sigma * s
        edges = [lo + (hi - lo) * i / nb for i in range(nb + 1)]
        mids = [math.exp(0.5 * (a + b)) for a, b in zip(edges, edges[1:])]
        w = [_norm_cdf((b - mu) / s) - _norm_cdf((a - mu) / s) for a, b in zip(edges, edges[1:])]
        return _from_weights(mids, w, cfg.basis)

    raise ValueError(f"unknown size distribution kind {cfg.kind!r} (mono, normal, lognormal, bins)")


def _volume_percentile(classes: List[SizeClass], q: float) -> float:
    """Diameter below which a fraction q of the solid volume lies (linear interpolation)."""
    cs = sorted(classes, key=lambda c: c.diameter)
    if len(cs) == 1:
        return cs[0].diameter
    cum = 0.0
    # treat each class as a point mass placed at its diameter; interpolate the CDF
    pts = []
    for c in cs:
        cum += c.mass_fraction
        pts.append((c.diameter, cum - 0.5 * c.mass_fraction))
    if q <= pts[0][1]:
        return pts[0][0]
    for (d0, c0), (d1, c1) in zip(pts, pts[1:]):
        if c0 <= q <= c1:
            return d0 + (d1 - d0) * (q - c0) / (c1 - c0) if c1 > c0 else d0
    return pts[-1][0]


def summarize(powder: PowderConfig) -> PowderSummary:
    classes = size_classes(powder.size)
    rho = powder.density
    if rho <= 0:
        raise ValueError("powder density must be > 0")
    target = powder.target_mass_mg * 1e-6
    if target <= 0:
        raise ValueError("target mass must be > 0")
    mean_mass = sum(c.number_fraction * rho * c.volume for c in classes)
    n = max(1, round(target / mean_mass))
    return PowderSummary(
        classes=classes,
        density=rho,
        target_mass=target,
        n_particles=int(n),
        expected_mass=n * mean_mass,
        solid_volume=n * mean_mass / rho,
        d_min=min(c.diameter for c in classes),
        d_max=max(c.diameter for c in classes),
        d10_v=_volume_percentile(classes, 0.10),
        d50_v=_volume_percentile(classes, 0.50),
        d90_v=_volume_percentile(classes, 0.90),
        d_mean_n=sum(c.number_fraction * c.diameter for c in classes),
    )
