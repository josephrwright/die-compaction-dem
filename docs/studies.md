# Studies: distributions, sweeps and post-processing

This page covers the three pieces for systematic work on particle size distributions (PSDs):
size-distribution families with exact matching, the sweep runner, and post-processing.
It also covers cohesion and contact-force output, for force-chain work.

## 1. Size-distribution families and exact matching

`powder.size.kind` is one of:

| kind | parameters | default class spacing |
|---|---|---|
| `mono` | `d50` = the diameter | – |
| `normal` | mean `d50`, std `sigma` [m]; truncated at ± `n_sigma` | linear |
| `lognormal` | median `d50`, geometric std `sigma_g`; ± `n_sigma` | log |
| `weibull` | Rosin–Rammler, median `d50`, shape `weibull_k` (larger = narrower); `tail` dropped per side | log |
| `skewnormal` | location `d50`, scale `sigma`, shape `skew_alpha` (> 0: tail toward coarse) | linear |
| `uniform` | flat over `d50 (1 ± half_width)` | linear |
| `bimodal` | two lognormal modes at `d50` and `d50·mode_ratio`, each `sigma_g`, `coarse_fraction` in the coarse mode | log |
| `bins` | explicit `bins: [{diameter, fraction}]` | – |
| `measured` | `measured_file`: CSV with columns `d_um, cum_pct` (cumulative undersize, %) | log |

`basis` says whether the parameters (or bin fractions, or the measured curve) describe the
**volume** (= mass) distribution, as laser diffraction reports it, or the **number** distribution.
Continuous kinds are cut into `n_bins` classes. Every particle in a class gets the class's
representative diameter: the midpoint, or the geometric midpoint for log spacing.

### Descriptors (computed on the discretised distribution, i.e. what is simulated)

* Means from the class diameters, by number: `mean_n` = D[1,0], `D32` = Sauter mean,
  `D43` = volume-weighted mean. `cv_n` = polydispersity (std/mean), `skew_n`, `kurt_n` (excess).
* Percentiles from the volume histogram, with each class spread uniformly over its bin (as
  laser-diffraction software reports them): `d10_v`, `d50_v`, `d90_v`,
  `span = (d90 − d10)/d50`, and `d50_n` from the number histogram.

### Exact matching

```yaml
powder:
  size:
    kind: weibull
    n_bins: 9
    match: {location: d50_v, value: 3.0e-4, span: 0.8}
```

`match.span` solves the family's free parameter by bisection until the span of the
*discretised* distribution equals the target. The free parameter is `sigma`, `sigma_g`,
`weibull_k`, `half_width` or, for bimodal, `match.free` from `mode_ratio | sigma_g | coarse_fraction`.
All diameters are then scaled so `match.location` (any descriptor above) equals `value`.
Scaling changes no fraction and no span, so both hold to ~1e-9, whatever the bin count.

If a span cannot be reached, generation stops with the reachable range rather than giving an
approximate answer. This happens when the classes are too few, or when the span jumps because a
size class empties.

Two consequences to keep in mind:
* Holding d50 and span fixed while changing shape or bin count still changes the other
  descriptors (D32, skewness...). The manifest records all of them, so you can regress against
  any of them later.
* Volume-based distributions with a long fine tail (normal or negatively skewed with a large span)
  produce many small particles. The time step follows the smallest one, so check the particle
  count and cost before running. `diegen check` and `diegen sweep --check` print both.

## 2. Sweeps

```bash
diegen sweep studies/which_mean.yaml --check   # list cases, particle counts, cost estimate
diegen sweep studies/which_mean.yaml           # write studies/which_mean/
cd studies/which_mean && ./run_all.sh -j 4      # run (LIGGGHTS / MPI_RANKS from local.cfg)
```

A sweep file names a `base` config, and then:
* `set`: overrides for all cases, as dotted paths;
* `cases`: optional named variants;
* `grid`: a Cartesian product;
* `replicates`: independent packings, using a different seed per replicate, shared across variants.

A variant can be the monosized equivalent of another one:

```yaml
cases:
  - name: lognormal
    set: {powder.size.kind: lognormal, powder.size.match.span: 1.0}
  - {name: mono_D32, equivalent: {of: lognormal, by: D32}}
```

The study folder contains:
* one case directory per run, each with its own `case.yaml`;
* `manifest.csv`, with every override, the descriptors, particle count, time step and cost estimate;
* `cases.txt` and `run_all.sh`, which skips finished cases (a `DONE` file) and runs `-j` cases in parallel.

Example studies in `studies/` (base `_common_12mm.yaml`: 12 mm die, 1 g, E = 5 GPa, μ = 0.3):

| file | question |
|---|---|
| `which_mean.yaml` | Which mean (D[1,0], D32, D43, d50) makes a monosized powder match a lognormal? |
| `bin_convergence.yaml` | How many size classes does a continuous PSD need (d50 and span held exactly)? |
| `shape_at_fixed_span.yaml` | Is span enough? Seven shapes with identical d50 and span |
| `bimodal_bridge.yaml` | From a 5:1 binary mixture (narrow modes) to a broad unimodal PSD, D32 fixed |

**Cost.** Run `--check` first. With E = 5 GPa the time step is ~10 ns for 100–150 µm particles, so
these studies need thousands of core-hours as written. The estimate assumes 3×10⁵
particle-steps per core-second; calibrate it with one of your own runs. To make a study cheaper:
use fewer replicates for a first pass, use less mass if you can accept a thinner bed (see the
bed-thickness warning), or use a lower modulus for exploration and confirm the key cases at 5 GPa.

## 3. Post-processing

```bash
diegen post studies/which_mean --rc-ref "variant=lognormal"
diegen post studies/bimodal_bridge --rc-ref "variant=..." --rc-by powder.size.sigma_g --rc-x powder.size.sigma_g
diegen post path/to/one_case --contacts
```

Writes `post/` inside the study or case:

| file | content |
|---|---|
| `results.csv` | one row per run: manifest columns + metrics |
| `groups.csv` | replicate mean and `_std` of every metric per physical case |
| `curves.csv` | punch pressure vs relative density per group (mean, std) on the `--rd` grid |
| `rc.csv` | relative compressibility RC(RD) = P(case)/P(reference), mean and std over replicates |
| `contacts.csv` | contact-network measures per snapshot (with `--contacts`) |
| `report.html` | compressibility curves with replicate bands, metrics table, RC lines or RC map (`--rc-x`), contact plots |

**Metrics per run.** These come from the loading branch, i.e. the points where relative density
reaches a new maximum:
* `rd_onset`: relative density at the onset of load;
* `p_rdXX`: pressure at relative density XX;
* Kawakita `a`, `b` with the initial density `kawakita_rd0` fitted, Heckel `K`, `Py` (fitted over
  20–80 % of the peak pressure), compaction work, and elastic recovery after unloading.

**RC pairing.** Cases pair with the reference that has the same values of `--rc-by`. Replicates
pair by `rep` when both sides have it. With the distribution as reference and a monosized powder
as the case, RC matches the manuscript's definition (σ_mono / σ_distribution).

## 4. Cohesion and force chains

```yaml
material:
  cohesion: {model: sjkr, energy_density: {particle_particle: 1.0e5, particle_wall: 0.0}}   # J/m^3
output:
  contacts: {enabled: true, every: 5000}
```

* **Cohesion** uses LIGGGHTS' simplified JKR model (`sjkr`, or `sjkr2` with a different contact
  area): an attractive normal force equal to the energy density times the contact area, acting
  while particles overlap. It has no range and forms no bonds, so it models adhesion, not a
  bonded compact.
* **Contacts.** Each snapshot writes `contacts_<step>.local` (`compute pair/gran/local`: positions,
  ids, force, normal force, contact area, overlap) and `cparticles_<step>.liggghts` (id, radius,
  position). `diegen post --contacts` reports, at each snapshot's relative density:
  * coordination number (overall and by size class) and the rattler fraction;
  * load share by class pair (e.g. coarse–coarse vs coarse–fine);
  * the strong network (contacts above the mean force): its share of contacts and load, and which
    class pairs carry it;
  * fabric anisotropy along the punch axis, for all contacts, force-weighted and strong contacts;
  * **force chains** by the Peters et al. (2005) criterion: particles whose major principal
    stress is above the mean, linked where both principal directions lie within `--chain-angle`
    (default 45°) of the branch vector between them. Groups of three or more count as chains.
    Reported: number, mean and maximum length, fraction of particles in chains, alignment with
    the punch axis, and over-representation of each size class in chains (`chain_enrich_cK`;
    above 1 means that class is over-represented).

Contact snapshots are large (one row per contact). Start with `every` near the number of
steps per 0.05 change in relative density.

References: Peters, Muthuswamy, Wibowo & Tordesillas (2005), Phys. Rev. E 72, 041307 (force-chain
criterion); Radjai, Wolf, Jean & Moreau (1998), Phys. Rev. Lett. 80, 61 (strong and weak networks).
