"""Derived quantities and sanity checks for a case, computed before any file is written.

The dashboard shows these, and the generator refuses to write a case that has
errors. Bed heights here are *estimates* (assumed settled packing); the LIGGGHTS
scripts measure the real bed from the restart file at run time.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List

from .config import CaseConfig
from .psd import PowderSummary, summarize

SETTLED_PACKING_GUESS = 0.60     # random packing of near-spheres, for estimates only
PARTICLE_STEPS_PER_CORE_S = 3e5  # very rough LIGGGHTS throughput, for the cost hint only


def rayleigh_time(radius: float, density: float, E: float, nu: float) -> float:
    G = E / (2.0 * (1.0 + nu))
    return math.pi * radius / (0.1631 * nu + 0.8766) * math.sqrt(density / G)


def hertz_time(radius: float, density: float, E: float, nu: float, v_impact: float) -> float:
    """Hertz contact duration of two equal spheres at relative speed v_impact."""
    if v_impact <= 0:
        return math.inf
    m = density * 4.0 / 3.0 * math.pi * radius ** 3
    m_eff, R_eff = m / 2.0, radius / 2.0
    E_eff = E / (2.0 * (1.0 - nu ** 2))
    return 2.87 * (m_eff ** 2 / (R_eff * E_eff ** 2 * v_impact)) ** 0.2


@dataclass
class CasePlan:
    powder: PowderSummary
    dt: float
    dt_rayleigh: float
    dt_hertz_fill: float
    skin: float
    # geometry
    box: tuple
    fill_radius: float
    fill_z_lo: float
    fill_z_hi: float
    bed_height_est: float
    approach_gap: float
    z_start_est: float
    z_final: float | None        # punch end height for geometric end conditions
    min_thickness: float
    # costs
    fill_steps_min: int
    compaction_steps_est: int | None
    particle_steps_est: float | None
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def make_plan(cfg: CaseConfig) -> CasePlan:
    errors: List[str] = []
    warnings: List[str] = []

    ps = summarize(cfg.powder)
    mp, mw = cfg.material.particle, cfg.material.wall
    rho = cfg.powder.density
    R, H = cfg.die.radius, cfg.die.height
    Rp = cfg.punch.radius

    # ---- time step and skin ---------------------------------------------
    dtR = rayleigh_time(ps.r_min, rho, mp.youngs_modulus, mp.poisson_ratio)
    dt = cfg.numerics.dt_fraction * dtR
    skin = cfg.numerics.skin_factor * ps.r_min
    if cfg.numerics.dt_fraction > 0.2:
        errors.append(f"dt_fraction = {cfg.numerics.dt_fraction} of the Rayleigh time is too large (use <= 0.2, typically 0.05-0.1).")
    elif cfg.numerics.dt_fraction > 0.1:
        warnings.append("dt is above 10 % of the Rayleigh time; fix check/timestep/gran will warn.")

    coh = cfg.material.cohesion
    if coh.model not in ("none", "sjkr", "sjkr2"):
        errors.append("material.cohesion.model must be none, sjkr or sjkr2.")
    elif coh.model != "none" and min(coh.energy_density.particle_particle, coh.energy_density.particle_wall) < 0:
        errors.append("Cohesion energy densities must be >= 0.")
    if cfg.output.contacts.enabled and cfg.output.contacts.every < 1:
        errors.append("output.contacts.every must be >= 1.")

    # ---- fill region ------------------------------------------------------
    fill_r = R - ps.r_max - cfg.fill.radial_clearance
    if fill_r <= ps.r_max:
        errors.append("Die radius is too small for the largest particle.")
        fill_r = max(fill_r, ps.r_max * 1.01)
    phi = cfg.fill.insertion_packing
    if not 0.01 < phi <= 0.5:
        errors.append("fill.insertion_packing must be between 0.01 and 0.5 (insert/pack jams above ~0.35).")
        phi = min(max(phi, 0.01), 0.5)
    elif phi > 0.35:
        warnings.append("insertion_packing > 0.35: fix insert/pack may not place all particles.")
    fill_z_lo = 0.25 * ps.r_min
    fill_h = ps.solid_volume / (phi * math.pi * fill_r ** 2)
    fill_z_hi = fill_z_lo + max(fill_h, 2.2 * ps.d_max)
    if fill_z_hi > H:
        errors.append(f"The insertion region needs {fill_z_hi*1e3:.1f} mm but the die is only {H*1e3:.1f} mm tall: "
                      "raise insertion_packing, lower the mass, or use a taller die.")

    v_impact = math.sqrt(2 * cfg.numerics.gravity * max(fill_z_hi, 1e-9))
    dtH = hertz_time(ps.r_min, rho, mp.youngs_modulus, mp.poisson_ratio, v_impact)
    if dt > 0.1 * dtH:
        warnings.append(f"dt is {dt/dtH*100:.0f} % of the Hertz time at the free-fall impact speed "
                        f"({v_impact:.2f} m/s); check/timestep/gran will warn.")

    # ---- punch / die ------------------------------------------------------
    gap = R - Rp
    if gap <= 0:
        errors.append("Punch radius must be smaller than the die radius.")
    elif gap >= ps.d_min:
        warnings.append(f"Punch-die clearance ({gap*1e6:.0f} um) is larger than the smallest particle "
                        f"({ps.d_min*1e6:.0f} um): particles can escape past the punch.")
    ratio = 2 * R / ps.d_max
    if ratio < 10:
        warnings.append(f"Die/particle diameter ratio is only {ratio:.1f}; strong wall effects expected.")
    if ps.d_max / ps.d_min > 20:
        warnings.append(f"Largest/smallest particle ratio is {ps.d_max/ps.d_min:.0f}: the time step is set by the "
                        "fines, so this case is expensive; check the lower truncation of the distribution.")

    # ---- compaction -------------------------------------------------------
    cc = cfg.compaction
    bed_h = ps.solid_volume / (SETTLED_PACKING_GUESS * math.pi * R ** 2)
    bed_top = bed_h  # estimate
    gap0 = cc.approach_gap if cc.approach_gap is not None else 5.0 * ps.d_max
    z_start = bed_top + gap0
    min_th = cc.min_thickness if cc.min_thickness is not None else 2.0 * ps.d_max
    if z_start > H:
        errors.append("Estimated punch start height is above the top of the die.")

    end = cc.end
    z_final = None
    if end.kind == "thickness":
        z_final = end.value
    elif end.kind == "relative_density":
        if not 0 < end.value < 1:
            errors.append("relative_density end value must be between 0 and 1.")
        else:
            z_final = ps.solid_volume / (math.pi * R ** 2 * end.value)
    elif end.kind in ("max_pressure", "max_force"):
        if end.value <= 0:
            errors.append(f"{end.kind} end value must be > 0.")
    else:
        errors.append(f"Unknown end condition {end.kind!r}.")

    h_dense = ps.solid_volume / (math.pi * R ** 2 * 0.8)     # bed height at relative density 0.8
    if h_dense < 5 * ps.d_max:
        warnings.append(f"At relative density 0.8 the bed is only {h_dense/ps.d_max:.1f} largest-particle diameters "
                        "thick: the largest particles span much of the compact (finite-size effect). "
                        "Increase the mass or use smaller particles to compare with bulk behaviour.")
    if z_final is not None:
        if z_final < min_th:
            warnings.append(f"Final thickness {z_final*1e3:.3f} mm is below the safety floor "
                            f"min_thickness = {min_th*1e3:.3f} mm; the run will stop at the floor.")
        if z_final >= bed_h:
            warnings.append("Target thickness/density may already be reached by the settled bed "
                            f"(estimated bed height {bed_h*1e3:.2f} mm); the script checks this at run time.")

    if cc.control not in ("displacement", "force"):
        errors.append("compaction.control must be 'displacement' or 'force'.")
    if cc.control == "force":
        fc = cc.force
        if fc.vel_max >= skin / (2 * dt):
            errors.append(f"Servo vel_max ({fc.vel_max} m/s) must be < skin/(2 dt) = {skin/(2*dt):.3g} m/s "
                          "(LIGGGHTS refuses otherwise). Lower vel_max or raise numerics.skin_factor.")
        if end.kind in ("thickness", "relative_density") and fc.max_force <= 0:
            errors.append("Force control with a thickness/density end needs compaction.force.max_force > 0.")
        if fc.kp <= 0 and fc.ki <= 0 and fc.kd <= 0:
            errors.append("At least one servo gain (kp, ki, kd) must be > 0.")
        v_load = fc.vel_max
        if cc.dwell.mode not in ("hold_position", "hold_force"):
            errors.append("dwell.mode must be hold_position or hold_force.")
    else:
        v_load = cc.displacement.speed
        if v_load <= 0:
            errors.append("Punch speed must be > 0.")
        if cc.dwell.mode == "hold_force":
            warnings.append("dwell.mode hold_force needs force control; the punch will hold its position instead.")
        if v_load * dt * cc.check_every > 0.05 * ps.d_min and end.kind in ("max_pressure", "max_force"):
            warnings.append("The punch moves more than 5 % of d_min between end-condition checks; "
                            "lower compaction.check_every for a sharper stop.")
    if v_load > 0 and v_load * dt > 0.5 * skin:
        errors.append("The punch moves more than half the neighbor skin per step.")

    # quasi-static hint: punch speed vs particle sound speed
    c_sound = math.sqrt(mp.youngs_modulus / rho)
    if v_load > 0.05 * c_sound:
        warnings.append(f"Punch speed is {v_load/c_sound*100:.0f} % of the particle wave speed "
                        f"({c_sound:.1f} m/s); the compaction is not quasi-static.")

    # ---- cost estimate ------------------------------------------------------
    fill_steps = math.ceil(cfg.fill.t_relax_min / dt) if dt > 0 else 0
    comp_steps = None
    if v_load > 0:
        stroke = z_start - (z_final if z_final is not None else max(min_th, 0.7 * bed_h))
        comp_steps = math.ceil(max(stroke, 0) / (v_load * dt))
        comp_steps += math.ceil(cc.dwell.time / dt)
    pst = (fill_steps + (comp_steps or 0)) * ps.n_particles

    if ps.n_particles > 2_000_000:
        warnings.append(f"{ps.n_particles:,} particles: expect a long run.")

    box_r = 1.2 * R
    box = (-box_r, box_r, -box_r, box_r, -0.1 * H, 1.25 * H)

    return CasePlan(
        powder=ps, dt=dt, dt_rayleigh=dtR, dt_hertz_fill=dtH, skin=skin, box=box,
        fill_radius=fill_r, fill_z_lo=fill_z_lo, fill_z_hi=fill_z_hi,
        bed_height_est=bed_h, approach_gap=gap0, z_start_est=z_start, z_final=z_final,
        min_thickness=min_th, fill_steps_min=fill_steps, compaction_steps_est=comp_steps,
        particle_steps_est=pst, errors=errors, warnings=warnings,
    )


def core_hours(plan: CasePlan) -> float:
    return (plan.particle_steps_est or 0) / PARTICLE_STEPS_PER_CORE_S / 3600.0
