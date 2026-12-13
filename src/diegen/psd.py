"""Particle size distributions -> discrete size classes for LIGGGHTS, with exact matching.

Every distribution is reduced to size classes. Each class has a bin [lo, hi], a
representative diameter (all its particles get that diameter), a number fraction and
a mass (= volume, single density) fraction.

Descriptors are computed on the *discretised* distribution, i.e. on what LIGGGHTS
will actually simulate:

* moments from the representative diameters (number basis):
  mean_n = D[1,0], D32 = Sauter mean D[3,2], D43 = De Brouckere mean D[4,3],
  cv_n (polydispersity: std/mean), skew_n, kurt_n (excess)
* percentiles from the volume histogram, spreading each class's volume uniformly
  across its bin (the way laser-diffraction software reports d10/d50/d90):
  d10_v, d50_v, d90_v, span = (d90 - d10)/d50; d50_n from the number histogram.

`MatchConfig` holds a location descriptor and the span exactly: the family's free
parameter is solved by bisection so the span matches, then all diameters are scaled
so the location matches (scaling leaves span and every fraction unchanged).

LIGGGHTS' ``particledistribution/discrete`` is *mass-based*, so the generator writes
the mass fractions.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, replace
from typing import Callable, Dict, List, Tuple

from .config import PowderConfig, SizeConfig

LOCATIONS = ("d50_v", "d10_v", "d90_v", "mean_n", "D32", "D43", "d50_n")
KINDS = ("mono", "normal", "lognormal", "weibull", "skewnormal", "uniform", "bimodal", "bins", "measured")
# parameter adjusted to match the span, per family (first = default), with its search bracket
FREE_PARAMS: Dict[str, Dict[str, Tuple[float, float]]] = {
    "normal": {"sigma": (1e-5, 0.6)},                  # bracket relative to d50
    "lognormal": {"sigma_g": (1.0001, 12.0)},
    "weibull": {"weibull_k": (0.25, 500.0)},
    "skewnormal": {"sigma": (1e-5, 3.0)},              # relative to d50
    "uniform": {"half_width": (1e-6, 0.999)},
    "bimodal": {"mode_ratio": (1.0001, 60.0), "sigma_g": (1.0001, 6.0), "coarse_fraction": (1e-4, 1 - 1e-4)},
}
RELATIVE_FREE = {("normal", "sigma"), ("skewnormal", "sigma")}


@dataclass
class SizeClass:
    diameter: float          # representative diameter [m]
    number_fraction: float
    mass_fraction: float
    lo: float = 0.0          # bin edges [m] (lo == hi for a single exact size)
    hi: float = 0.0

    @property
    def radius(self) -> float:
        return 0.5 * self.diameter

    @property
    def volume(self) -> float:
        return math.pi / 6.0 * self.diameter ** 3

    def scaled(self, s: float) -> "SizeClass":
        return replace(self, diameter=self.diameter * s, lo=self.lo * s, hi=self.hi * s)


@dataclass
class Descriptors:
    mean_n: float
    D32: float
    D43: float
    cv_n: float
    skew_n: float
    kurt_n: float
    d10_v: float
    d50_v: float
    d90_v: float
    d50_n: float
    d_min: float
    d_max: float

    @property
    def span(self) -> float:
        return (self.d90_v - self.d10_v) / self.d50_v

    def get(self, name: str) -> float:
        return self.span if name == "span" else getattr(self, name)

    def as_dict(self) -> Dict[str, float]:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["span"] = self.span
        return d


# --------------------------------------------------------------------------
# Descriptors of a discrete distribution
# --------------------------------------------------------------------------
def _hist_percentile(classes: List[SizeClass], weights: List[float], q: float) -> float:
    """Percentile of a histogram whose class weights are spread uniformly over [lo, hi]."""
    pairs = sorted(zip(classes, weights), key=lambda cw: cw[0].diameter)
    cum = 0.0
    for c, w in pairs:
        if w <= 0:
            continue
        if cum + w >= q - 1e-15:
            if c.hi <= c.lo:
                return c.diameter
            f = min(max((q - cum) / w, 0.0), 1.0)
            return c.lo + f * (c.hi - c.lo)
        cum += w
    last = pairs[-1][0]
    return last.hi if last.hi > last.lo else last.diameter


def describe(classes: List[SizeClass]) -> Descriptors:
    n = [c.number_fraction for c in classes]
    d = [c.diameter for c in classes]
    M = [sum(ni * di ** k for ni, di in zip(n, d)) for k in range(5)]
    mean = M[1] / M[0]
    var = sum(ni * (di - mean) ** 2 for ni, di in zip(n, d)) / M[0]
    sd = math.sqrt(max(var, 0.0))
    if sd > 1e-12 * mean:
        skew = sum(ni * ((di - mean) / sd) ** 3 for ni, di in zip(n, d)) / M[0]
        kurt = sum(ni * ((di - mean) / sd) ** 4 for ni, di in zip(n, d)) / M[0] - 3.0
    else:
        sd, skew, kurt = 0.0, 0.0, 0.0
    mw = [c.mass_fraction for c in classes]
    return Descriptors(
        mean_n=mean, D32=M[3] / M[2], D43=M[4] / M[3], cv_n=sd / mean, skew_n=skew, kurt_n=kurt,
        d10_v=_hist_percentile(classes, mw, 0.10), d50_v=_hist_percentile(classes, mw, 0.50),
        d90_v=_hist_percentile(classes, mw, 0.90), d50_n=_hist_percentile(classes, n, 0.50),
        d_min=min(d), d_max=max(d),
    )


# --------------------------------------------------------------------------
# Continuous families
# --------------------------------------------------------------------------
def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _owens_t(h: float, a: float, n: int = 200) -> float:
    """Owen's T function by Simpson integration (adequate for skew-normal CDFs)."""
    if a == 0:
        return 0.0
    sgn = 1.0 if a > 0 else -1.0
    a = abs(a)
    hh = h * h / 2.0

    def f(x):
        return math.exp(-hh * (1 + x * x)) / (1 + x * x)
    step = a / n
    s = f(0) + f(a) + sum((4 if i % 2 else 2) * f(i * step) for i in range(1, n))
    return sgn * s * step / 3.0 / (2 * math.pi)


def _quantile(cdf: Callable[[float], float], q: float, lo: float, hi: float) -> float:
    while cdf(hi) < q:
        hi = hi + abs(hi - lo)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if cdf(mid) < q:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _family(cfg: SizeConfig) -> Tuple[Callable[[float], float], float, float, str]:
    """(cdf in cfg.basis, support lo, support hi, default spacing) for a continuous kind."""
    k, m = cfg.kind, cfg.d50
    if m <= 0:
        raise ValueError("d50 must be > 0")
    if k == "normal":
        s = cfg.sigma
        if s <= 0:
            raise ValueError("normal: sigma must be > 0")
        return (lambda d: _phi((d - m) / s)), max(m - cfg.n_sigma * s, 0.05 * m), m + cfg.n_sigma * s, "linear"
    if k == "lognormal":
        if cfg.sigma_g <= 1:
            raise ValueError("lognormal: sigma_g must be > 1")
        ls = math.log(cfg.sigma_g)

        def cdf(d):
            return _phi(math.log(d / m) / ls) if d > 0 else 0.0
        return cdf, m * math.exp(-cfg.n_sigma * ls), m * math.exp(cfg.n_sigma * ls), "log"
    if k == "weibull":
        kk = cfg.weibull_k
        if kk <= 0:
            raise ValueError("weibull: weibull_k must be > 0")
        lam = m / math.log(2.0) ** (1.0 / kk)

        def cdf(d):
            return 1.0 - math.exp(-((d / lam) ** kk)) if d > 0 else 0.0
        lo = lam * (-math.log(1 - cfg.tail)) ** (1 / kk)
        hi = lam * (-math.log(cfg.tail)) ** (1 / kk)
        return cdf, lo, hi, "log"
    if k == "skewnormal":
        w, a = cfg.sigma, cfg.skew_alpha
        if w <= 0:
            raise ValueError("skewnormal: sigma must be > 0")

        def cdf(d):
            z = (d - m) / w
            return _phi(z) - 2.0 * _owens_t(z, a)
        lo = _quantile(cdf, cfg.tail, m - 12 * w, m + 12 * w)
        hi = _quantile(cdf, 1 - cfg.tail, m - 12 * w, m + 12 * w)
        return cdf, max(lo, 0.02 * m), hi, "linear"
    if k == "uniform":
        h = cfg.half_width
        if not 0 < h < 1:
            raise ValueError("uniform: half_width must be in (0, 1)")
        a, b = m * (1 - h), m * (1 + h)
        return (lambda d: min(max((d - a) / (b - a), 0.0), 1.0)), a, b, "linear"
    if k == "bimodal":
        if cfg.sigma_g <= 1 or cfg.mode_ratio <= 1 or not 0 < cfg.coarse_fraction < 1:
            raise ValueError("bimodal: needs sigma_g > 1, mode_ratio > 1, 0 < coarse_fraction < 1")
        ls, mc, f = math.log(cfg.sigma_g), m * cfg.mode_ratio, cfg.coarse_fraction

        def cdf(d):
            if d <= 0:
                return 0.0
            return (1 - f) * _phi(math.log(d / m) / ls) + f * _phi(math.log(d / mc) / ls)
        return cdf, m * math.exp(-cfg.n_sigma * ls), mc * math.exp(cfg.n_sigma * ls), "log"
    raise ValueError(f"unknown size distribution kind {k!r}; choose from {KINDS}")


def midpoint_edges(diams: List[float]) -> List[Tuple[float, float]]:
    """Bins around arbitrary class diameters: midpoints between neighbours, ends mirrored."""
    order = sorted(range(len(diams)), key=lambda i: diams[i])
    d = [diams[i] for i in order]
    if len(d) == 1:
        e = [(d[0], d[0])]
    else:
        mids = [0.5 * (a + b) for a, b in zip(d, d[1:])]
        lo0 = max(d[0] - (mids[0] - d[0]), 0.5 * d[0])
        hiN = d[-1] + (d[-1] - mids[-1])
        bounds = [lo0] + mids + [hiN]
        e = list(zip(bounds, bounds[1:]))
    out: List[Tuple[float, float]] = [(0.0, 0.0)] * len(diams)
    for k, i in enumerate(order):
        out[i] = e[k]
    return out


def _from_weights(diams, weights, basis, edges=None) -> List[SizeClass]:
    if len(diams) != len(weights) or not diams:
        raise ValueError("size classes: diameters and fractions must be non-empty and the same length")
    if any(d <= 0 for d in diams):
        raise ValueError("size classes: all diameters must be > 0")
    if any(w < 0 for w in weights) or sum(weights) <= 0:
        raise ValueError("size classes: fractions must be >= 0 and not all zero")
    if basis == "number":
        n, mm = list(weights), [w * d ** 3 for w, d in zip(weights, diams)]
    elif basis in ("volume", "mass"):
        mm, n = list(weights), [w / d ** 3 for w, d in zip(weights, diams)]
    else:
        raise ValueError(f"size basis must be 'number' or 'volume', got {basis!r}")
    if edges is None:
        edges = midpoint_edges(diams)
    sn, sm = sum(n), sum(mm)
    out = [SizeClass(d, ni / sn, mi / sm, lo, hi)
           for d, ni, mi, (lo, hi) in zip(diams, n, mm, edges) if ni > 0 and mi / sm > 1e-12]
    # renormalise after dropping empty classes
    sn2, sm2 = sum(c.number_fraction for c in out), sum(c.mass_fraction for c in out)
    out = [replace(c, number_fraction=c.number_fraction / sn2, mass_fraction=c.mass_fraction / sm2) for c in out]
    out.sort(key=lambda c: -c.diameter)  # coarse -> fine, like the original script
    return out


def _bins_from_cdf(cdf, a, b, nb, spacing, basis) -> List[SizeClass]:
    if nb < 1:
        raise ValueError("n_bins must be >= 1")
    if spacing == "log":
        la, lb = math.log(a), math.log(b)
        edges = [math.exp(la + (lb - la) * i / nb) for i in range(nb + 1)]
        reps = [math.sqrt(x * y) for x, y in zip(edges, edges[1:])]
    elif spacing == "linear":
        edges = [a + (b - a) * i / nb for i in range(nb + 1)]
        reps = [0.5 * (x + y) for x, y in zip(edges, edges[1:])]
    else:
        raise ValueError("spacing must be auto, linear or log")
    w = [max(cdf(y) - cdf(x), 0.0) for x, y in zip(edges, edges[1:])]
    return _from_weights(reps, w, basis, list(zip(edges, edges[1:])))


def _discretise(cfg: SizeConfig) -> List[SizeClass]:
    cdf, a, b, default_spacing = _family(cfg)
    spacing = default_spacing if cfg.spacing == "auto" else cfg.spacing
    return _bins_from_cdf(cdf, a, b, int(cfg.n_bins), spacing, cfg.basis)


def _measured(cfg: SizeConfig) -> List[SizeClass]:
    if not cfg.measured_file:
        raise ValueError("measured: set measured_file (CSV with columns d_um, cum_pct)")
    pts = []
    with open(cfg.measured_file, newline="") as fh:
        for row in csv.DictReader(fh):
            pts.append((float(row["d_um"]) * 1e-6, float(row["cum_pct"]) / 100.0))
    pts.sort()
    if len(pts) < 2 or pts[0][0] <= 0:
        raise ValueError("measured: need at least two rows with d_um > 0")
    if any(y1 < y0 - 1e-9 for (_, y0), (_, y1) in zip(pts, pts[1:])):
        raise ValueError("measured: cum_pct must be non-decreasing")
    lo_c, hi_c = pts[0][1], pts[-1][1]
    if hi_c <= lo_c:
        raise ValueError("measured: cumulative curve is flat")

    def cdf(d):  # log-linear interpolation of the cumulative curve
        if d <= pts[0][0]:
            return lo_c
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if d <= x1:
                return y0 + (y1 - y0) * (math.log(d / x0) / math.log(x1 / x0) if x1 > x0 else 1.0)
        return hi_c
    i0 = max(next(i for i, (_, y) in enumerate(pts) if y > lo_c + 1e-12) - 1, 0)
    i1 = next(i for i, (_, y) in enumerate(pts) if y >= hi_c - 1e-12)
    spacing = "log" if cfg.spacing == "auto" else cfg.spacing
    return _bins_from_cdf(cdf, pts[i0][0], pts[i1][0], int(cfg.n_bins), spacing, cfg.basis)


def _raw_classes(cfg: SizeConfig) -> List[SizeClass]:
    kind = cfg.kind.lower()
    if kind == "mono":
        return [SizeClass(cfg.d50, 1.0, 1.0, cfg.d50, cfg.d50)]
    if kind == "bins":
        return _from_weights([b.diameter for b in cfg.bins], [b.fraction for b in cfg.bins], cfg.basis)
    if kind == "measured":
        return _measured(cfg)
    return _discretise(cfg)


# --------------------------------------------------------------------------
# Exact matching
# --------------------------------------------------------------------------
def _solve_span(cfg: SizeConfig, target: float, free: str) -> SizeConfig:
    lo, hi = FREE_PARAMS[cfg.kind][free]
    if (cfg.kind, free) in RELATIVE_FREE:
        lo, hi = lo * cfg.d50, hi * cfg.d50

    def f(p):
        try:
            return describe(_raw_classes(replace(cfg, **{free: p}))).span - target
        except ValueError:
            return float("nan")
    flo, fhi = f(lo), f(hi)
    if not (flo * fhi <= 0):
        # scan for a bracket (span need not be monotonic in every parameter)
        grid = [lo * (hi / lo) ** (i / 80) for i in range(81)]
        vals = [f(p) for p in grid]
        for (p0, v0), (p1, v1) in zip(zip(grid, vals), zip(grid[1:], vals[1:])):
            if v0 * v1 <= 0:
                lo, hi, flo, fhi = p0, p1, v0, v1
                break
        else:
            reach = [v + target for v in vals if v == v]
            raise ValueError(f"span {target:g} is out of reach for {cfg.kind} with {cfg.n_bins} bin(s) by varying "
                             f"{free}: reachable span {min(reach):.4g}-{max(reach):.4g}")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        fm = f(mid)
        if fm == 0 or abs(hi - lo) <= 1e-14 * abs(hi):
            break
        if (fm < 0) == (flo < 0):
            lo, flo = mid, fm
        else:
            hi = mid
    best = min((lo, hi), key=lambda p: abs(f(p)))
    err = f(best)
    if not abs(err) <= 1e-7 * target:
        # the span jumps here (a size class empties or appears), so no value of `free` hits it
        a, b = f(lo) + target, f(hi) + target
        raise ValueError(f"span {target:g} falls in a jump of the discretised {cfg.kind} distribution when varying "
                         f"{free} (spans {min(a, b):.4g} and {max(a, b):.4g} on either side); change n_bins, "
                         "spacing or the free parameter")
    return replace(cfg, **{free: best})


def resolve(cfg: SizeConfig) -> Tuple[List[SizeClass], SizeConfig]:
    """Size classes after matching, and the parameters that produced them."""
    m = cfg.match
    work = cfg
    if m.span is not None:
        if cfg.kind not in FREE_PARAMS:
            raise ValueError(f"span matching needs a continuous family, not {cfg.kind!r}")
        if m.span <= 0:
            raise ValueError("match.span must be > 0")
        free = m.free or next(iter(FREE_PARAMS[cfg.kind]))
        if free not in FREE_PARAMS[cfg.kind]:
            raise ValueError(f"match.free for {cfg.kind} must be one of {list(FREE_PARAMS[cfg.kind])}")
        work = _solve_span(cfg, m.span, free)
    classes = _raw_classes(work)
    if m.location:
        if m.location not in LOCATIONS:
            raise ValueError(f"match.location must be one of {LOCATIONS}")
        if m.value <= 0:
            raise ValueError("match.value must be > 0")
        s = m.value / describe(classes).get(m.location)
        classes = [c.scaled(s) for c in classes]
        work = replace(work, d50=work.d50 * s, sigma=work.sigma * s)
    return classes, work


def size_classes(cfg: SizeConfig) -> List[SizeClass]:
    return resolve(cfg)[0]


# --------------------------------------------------------------------------
# Powder summary
# --------------------------------------------------------------------------
@dataclass
class PowderSummary:
    classes: List[SizeClass]
    desc: Descriptors
    resolved: SizeConfig         # family parameters after matching
    density: float
    target_mass: float           # [kg]
    n_particles: int
    expected_mass: float         # [kg], N * mean particle mass
    solid_volume: float          # [m^3], expected

    d_min = property(lambda self: self.desc.d_min)
    d_max = property(lambda self: self.desc.d_max)
    d10_v = property(lambda self: self.desc.d10_v)
    d50_v = property(lambda self: self.desc.d50_v)
    d90_v = property(lambda self: self.desc.d90_v)
    d_mean_n = property(lambda self: self.desc.mean_n)
    span = property(lambda self: self.desc.span)
    r_min = property(lambda self: 0.5 * self.desc.d_min)
    r_max = property(lambda self: 0.5 * self.desc.d_max)

    @property
    def expected_counts(self) -> List[float]:
        return [self.n_particles * c.number_fraction for c in self.classes]


def summarize(powder: PowderConfig) -> PowderSummary:
    classes, resolved = resolve(powder.size)
    rho = powder.density
    if rho <= 0:
        raise ValueError("powder density must be > 0")
    target = powder.target_mass_mg * 1e-6
    if target <= 0:
        raise ValueError("target mass must be > 0")
    mean_mass = sum(c.number_fraction * rho * c.volume for c in classes)
    n = max(1, round(target / mean_mass))
    return PowderSummary(classes=classes, desc=describe(classes), resolved=resolved, density=rho,
                         target_mass=target, n_particles=int(n), expected_mass=n * mean_mass,
                         solid_volume=n * mean_mass / rho)


def sample_diameters(classes: List[SizeClass], n: int, rng) -> List[float]:
    """Draw n diameters by number fraction, spread uniformly within each class's bin."""
    if len(classes) == 1:
        return [classes[0].diameter] * n
    picks = rng.choices(range(len(classes)), weights=[c.number_fraction for c in classes], k=n)
    out = []
    for i in picks:
        c = classes[i]
        out.append(rng.uniform(c.lo, c.hi) if c.hi > c.lo else c.diameter)
    return out
