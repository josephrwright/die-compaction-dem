"""Case configuration: one YAML file drives both LIGGGHTS input scripts.

All values are SI (m, kg, s, Pa, N) unless the field name says otherwise
(e.g. ``target_mass_mg``). Every field has a default, so a config file only
needs the values you want to change.
"""
from __future__ import annotations

import copy
import dataclasses
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, List, Optional

import yaml


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------
@dataclass
class DieConfig:
    radius: float = 0.010          # die bore radius [m]
    height: float = 0.040          # die wall height [m]
    n_theta: int = 48              # facets around the circumference
    dz_max: float = 0.002          # max height of a wall facet [m]
    dr_max: float = 0.0025         # max radial width of a bottom-punch ring [m]
    stl: Optional[str] = None      # use this existing die STL instead of generating one


@dataclass
class PunchConfig:
    radius: float = 0.0098         # upper punch face radius [m]
    n_theta: int = 48
    dr_max: float = 0.0025
    stl: Optional[str] = None      # existing punch STL (flat, at z = 0, normal facing -z)


# --------------------------------------------------------------------------
# Powder
# --------------------------------------------------------------------------
@dataclass
class SizeBin:
    diameter: float                # [m]
    fraction: float                # weight of this bin (basis given by SizeConfig.basis)


@dataclass
class MatchConfig:
    """Hold chosen descriptors of the *discretised* distribution exactly.

    The free shape parameter is solved so the volume span matches `span`, then all
    diameters are scaled so the `location` descriptor equals `value`. Scaling does
    not change span, so both hold exactly (to ~1e-10).
    """
    location: Optional[str] = None     # None | d50_v | d10_v | d90_v | mean_n (D[1,0]) | D32 (Sauter) | D43 | d50_n
    value: float = 300e-6              # target for `location` [m]
    span: Optional[float] = None       # target volume span (d90-d10)/d50; None = leave as is
    free: Optional[str] = None         # parameter adjusted to hit `span`; None = family default


@dataclass
class SizeConfig:
    # mono       : every particle has diameter `d50`
    # normal     : Gaussian in diameter, mean d50, std `sigma` [m]
    # lognormal  : median d50, geometric std `sigma_g` (>1)
    # weibull    : Rosin-Rammler, median d50, shape `weibull_k` (larger = narrower)
    # skewnormal : location d50, scale `sigma` [m], shape `skew_alpha` (>0 = tail to coarse)
    # uniform    : flat between d50*(1-half_width) and d50*(1+half_width)
    # bimodal    : two lognormal modes (median d50 and d50*mode_ratio, each sigma_g),
    #              `coarse_fraction` of the coarse mode (in `basis`)
    # bins       : explicit list in `bins`
    # measured   : tabulated cumulative distribution in `measured_file` (CSV)
    kind: str = "mono"
    d50: float = 300e-6            # nominal location [m] (see kinds above)
    sigma: float = 2e-6            # normal / skewnormal scale [m]
    sigma_g: float = 1.3           # lognormal / bimodal mode geometric std [-]
    weibull_k: float = 4.0
    skew_alpha: float = 4.0
    half_width: float = 0.2
    mode_ratio: float = 5.0
    coarse_fraction: float = 0.5
    basis: str = "volume"          # do the parameters / bin fractions describe "volume" (=mass) or "number"?
    n_bins: int = 9                # size classes used to discretise continuous kinds
    spacing: str = "auto"          # auto | linear | log  (auto: linear for normal/uniform, log otherwise)
    n_sigma: float = 3.0           # normal/lognormal/bimodal: truncate at +-n_sigma
    tail: float = 0.001            # weibull/skewnormal/uniform: drop this probability from each tail
    bins: List[SizeBin] = field(default_factory=list)
    measured_file: Optional[str] = None  # CSV with columns d_um, cum_pct (cumulative undersize, %, in `basis`)
    match: MatchConfig = field(default_factory=MatchConfig)


@dataclass
class PowderConfig:
    density: float = 1540.0        # true (skeletal) density [kg/m^3]
    target_mass_mg: float = 300.0  # powder mass to put in the die [mg]
    size: SizeConfig = field(default_factory=SizeConfig)


# --------------------------------------------------------------------------
# Material / contact
# --------------------------------------------------------------------------
@dataclass
class ElasticConfig:
    youngs_modulus: float = 5.0e6  # [Pa]
    poisson_ratio: float = 0.45


@dataclass
class PairValues:
    particle_particle: float = 0.5
    particle_wall: float = 0.5


@dataclass
class MaterialConfig:
    particle: ElasticConfig = field(default_factory=ElasticConfig)
    # Walls (die + punches) are atom type 2 so die-wall friction can differ from
    # inter-particle friction. Defaults equal the particle values (= original scripts).
    wall: ElasticConfig = field(default_factory=ElasticConfig)
    restitution: PairValues = field(default_factory=PairValues)
    friction: PairValues = field(default_factory=PairValues)
    rolling_friction_enabled: bool = False
    rolling_friction: PairValues = field(default_factory=lambda: PairValues(0.1, 0.1))
    cohesion: "CohesionConfig" = field(default_factory=lambda: CohesionConfig())


@dataclass
class CohesionConfig:
    # LIGGGHTS simplified JKR cohesion: extra attractive normal force = energy_density x contact area,
    # acting only while particles overlap (no range). sjkr2 uses a different contact-area formula.
    model: str = "none"                # none | sjkr | sjkr2
    energy_density: PairValues = field(default_factory=lambda: PairValues(1.0e5, 0.0))   # [J/m^3]


# --------------------------------------------------------------------------
# Part 1: fill and settle
# --------------------------------------------------------------------------
@dataclass
class FillConfig:
    insertion_packing: float = 0.30    # solid fraction inside the insertion region (insert/pack jams above ~0.35)
    radial_clearance: float = 0.0      # extra gap between insertion region and die wall [m] (r_max is always added)
    t_relax_min: float = 0.30          # minimum settling time before testing for rest [s]
    v_rest: float = 1.0e-3             # bed "at rest" when the fastest particle is slower than this [m/s]
    chunk_steps: int = 5000            # steps per extra settling chunk
    max_chunks: int = 100              # cap on extra chunks
    seed: int = 15485863               # first prime seed; others are derived from it


# --------------------------------------------------------------------------
# Part 2: compaction
# --------------------------------------------------------------------------
@dataclass
class DisplacementControl:
    speed: float = 0.05                # punch speed during loading [m/s]


@dataclass
class ForceControl:
    # Load ramp: target force rises at `rate` [N/s] up to the end value (or to
    # `max_force` when the end condition is geometric). rate <= 0 -> step load.
    rate: float = 2000.0
    max_force: float = 0.0             # force cap [N] when the end condition is thickness/relative_density
    vel_max: float = 0.05              # servo speed limit [m/s]; must be < skin/(2 dt)
    kp: float = 5.0                    # PID gains of the LIGGGHTS servo (default kp in LIGGGHTS is 0.01 -> very slow)
    ki: float = 0.0
    kd: float = 0.0
    tolerance: float = 0.02            # force end condition met when F >= (1 - tolerance) * target
    position_index: int = 9            # f_punch[i] holding the servo z position: [7-9] is the servo/reference
                                       # point in old and 3.8 builds ([10-12] is the COM in 3.8 only)


@dataclass
class EndCondition:
    # thickness        : punch face reaches z = value [m] above the bottom punch
    # relative_density : bed reaches solid fraction `value` (from punch position)
    # max_pressure     : mean punch pressure reaches `value` [Pa]
    # max_force        : punch force reaches `value` [N]
    kind: str = "relative_density"
    value: float = 0.70


@dataclass
class DwellConfig:
    time: float = 0.010                # [s]; 0 = no dwell
    mode: str = "hold_position"        # hold_position | hold_force (force control only)


@dataclass
class UnloadConfig:
    enabled: bool = False
    speed: float = 0.05                # displacement control: retraction speed [m/s]
    rate: float = 2000.0               # force control: unloading rate [N/s]
    residual_fraction: float = 0.01    # stop when F < residual_fraction * F_end


@dataclass
class CompactionConfig:
    control: str = "displacement"      # displacement | force
    approach_gap: Optional[float] = None  # punch start height above bed top [m]; None -> 5 * d_max
    displacement: DisplacementControl = field(default_factory=DisplacementControl)
    force: ForceControl = field(default_factory=ForceControl)
    end: EndCondition = field(default_factory=EndCondition)
    dwell: DwellConfig = field(default_factory=DwellConfig)
    unload: UnloadConfig = field(default_factory=UnloadConfig)
    check_every: int = 200             # steps between end-condition checks
    min_thickness: Optional[float] = None  # safety floor for the punch [m]; None -> 2 * d_max
    max_steps: int = 50_000_000        # hard cap on compaction steps


# --------------------------------------------------------------------------
# Numerics and output
# --------------------------------------------------------------------------
@dataclass
class NumericsConfig:
    dt_fraction: float = 0.05          # time step as fraction of the Rayleigh time of the smallest particle
    skin_factor: float = 1.0           # neighbor skin = skin_factor * r_min
    gravity: float = 9.81
    check_timestep_every: int = 1000


@dataclass
class DumpConfig:
    enabled: bool = True
    every: int = 1000
    format: str = "custom"             # custom (text, LIGGGHTS/ParaView reader) | vtk (custom/vtk; needs VTK build)
    fields: List[str] = field(default_factory=lambda: ["id", "type", "x", "y", "z", "vx", "vy", "vz", "radius"])


@dataclass
class OutputConfig:
    thermo_every: int = 1000
    fill_dump: DumpConfig = field(default_factory=DumpConfig)
    compact_dump: DumpConfig = field(default_factory=lambda: DumpConfig(
        every=200, format="vtk",
        fields=["id", "type", "x", "y", "z", "vx", "vy", "vz", "fx", "fy", "fz", "radius"]))
    mesh_vtk: bool = True
    mesh_vtk_every: int = 200
    history_every: int = 50            # punch_force.txt line interval [steps]
    restart_every: int = 0             # periodic restarts during compaction (0 = off)
    contacts: "ContactOutput" = field(default_factory=lambda: ContactOutput())


@dataclass
class ContactOutput:
    # Particle-particle contact forces during compaction (compute pair/gran/local + dump local),
    # with a matching particle dump (id radius x y z) at the same steps, for force-network analysis.
    enabled: bool = False
    every: int = 2000                  # steps between contact snapshots


@dataclass
class CaseConfig:
    case_name: str = "case"
    die: DieConfig = field(default_factory=DieConfig)
    punch: PunchConfig = field(default_factory=PunchConfig)
    powder: PowderConfig = field(default_factory=PowderConfig)
    material: MaterialConfig = field(default_factory=MaterialConfig)
    fill: FillConfig = field(default_factory=FillConfig)
    compaction: CompactionConfig = field(default_factory=CompactionConfig)
    numerics: NumericsConfig = field(default_factory=NumericsConfig)
    output: OutputConfig = field(default_factory=OutputConfig)

    # ---- (de)serialisation ------------------------------------------------
    def to_dict(self) -> dict:
        return dataclasses.asdict(self)

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self.to_yaml())

    @classmethod
    def from_dict(cls, data: dict | None) -> "CaseConfig":
        return _build(cls, data or {}, "")

    @classmethod
    def load(cls, path: str | Path) -> "CaseConfig":
        return cls.from_dict(yaml.safe_load(Path(path).read_text()))

    def copy(self) -> "CaseConfig":
        return copy.deepcopy(self)


def _build(cls, data: Any, where: str):
    """Recursively build dataclass ``cls`` from a dict, rejecting unknown keys."""
    if not isinstance(data, dict):
        raise TypeError(f"{where or 'config'}: expected a mapping, got {type(data).__name__}")
    known = {f.name: f for f in fields(cls)}
    unknown = set(data) - set(known)
    if unknown:
        raise KeyError(f"{where or 'config'}: unknown key(s) {sorted(unknown)}; allowed: {sorted(known)}")
    kwargs = {}
    hints = _resolved_hints(cls)
    for name, value in data.items():
        tp = hints[name]
        path = f"{where}.{name}" if where else name
        kwargs[name] = _coerce(tp, value, path)
    return cls(**kwargs)


def _resolved_hints(cls):
    import typing
    return typing.get_type_hints(cls)


def _coerce(tp, value, path):
    import typing
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if value is None:
        return None
    if origin is typing.Union:  # Optional[X]
        inner = [a for a in args if a is not type(None)][0]
        return _coerce(inner, value, path)
    if origin in (list, List):
        (inner,) = args
        return [_coerce(inner, v, f"{path}[{i}]") for i, v in enumerate(value)]
    if is_dataclass(tp):
        return _build(tp, value, path)
    if tp is float:
        return float(value)
    if tp is int:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"{path}: expected an integer, got {value}")
        return int(value)
    if tp is bool:
        if not isinstance(value, bool):
            raise ValueError(f"{path}: expected true/false, got {value!r}")
        return value
    if tp is str:
        return str(value)
    return value
