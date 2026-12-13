# die-compaction-dem

Generate LIGGGHTS input files for DEM **die filling** and **die compaction** of powders
from one configuration file, with a dashboard to set the case up and see it before you run:
a 3D view of the die, the particle size distribution (frequency + cumulative %), a simulated
micrograph of particles drawn from that distribution, and the compaction plan.

```
case.yaml ──► diegen ──► in.powder_fill_die   (part 1: insert powder, settle, write restart)
                     ├─► in.compact_die       (part 2: read restart, compact, dwell, unload)
                     ├─► meshes/die.stl, meshes/punch.stl
                     └─► case.yaml, README.txt (what was generated, and warnings)
```

Both scripts come from the same config, so part 1 and part 2 can no longer disagree
on density, particle size or material (the original scripts had to be kept in sync by hand;
see [docs/original_scripts_review.md](docs/original_scripts_review.md)).

## Quick start

**Easiest:** clone once, then use the two scripts in the repo folder.

```bash
git clone https://github.com/josephrwright/die-compaction-dem
cd die-compaction-dem
./start.sh          # Windows: start.bat   - opens the dashboard at http://localhost:8501
./update.sh         # Windows: update.bat  - pull the latest from GitHub and refresh dependencies
```

### Your local settings: `local.cfg`

The first run copies `local.cfg.example` to **`local.cfg`**: settings for *this* computer. Git ignores it,
so `update` never overwrites it; when an update adds a new setting, it is appended to your file with its default.

| Key | Meaning |
|---|---|
| `PYTHON` | Python 3.10+ used to build `.venv`. Empty = auto-detect. Must be the interpreter itself, e.g. `C:\Users\you\AppData\Local\Programs\Python\Python313\python.exe` (not a Start-menu `.lnk`). Changing it rebuilds `.venv`. |
| `PORT`, `HOST` | Dashboard address (default `127.0.0.1:8501`). `./start.sh 8600` overrides the port for one run. |

Format: `KEY=value`, no spaces around `=`, no quotes, `#` for comments. Write paths out in full
(`%VARIABLES%` are not expanded). `python -m diegen.localcfg` prints the effective settings.

On **Windows** you need [Git for Windows](https://git-scm.com/download/win) and Python 3.10+ from python.org.
Without `PYTHON` set, the `.bat` scripts try the `py` launcher, `python`, then the standard install folder
`%LOCALAPPDATA%\Programs\Python\Python3xx`. A folder downloaded as a ZIP cannot be updated; clone it with git.
Under **WSL**, use the `.sh` scripts from a WSL terminal (clone into your Linux home, not `/mnt/c`).

Both scripts keep their own Python environment in `.venv/` (created on first run; needs Python 3.10+).
`update` stops without changing anything if you have uncommitted edits to tracked files;
your generated `cases/` and LIGGGHTS output are ignored by git and never touched.

**By hand:**


```bash
pip install -e ".[dashboard,dev]"

python app/dashboard.py                        # dashboard at http://localhost:8501
diegen check configs/reference_normal_300mg.yaml   # derived values, warnings, errors
diegen generate configs/reference_normal_300mg.yaml -o cases/ref
cd cases/ref && lmp -in in.powder_fill_die && lmp -in in.compact_die
```

Run LIGGGHTS with `-in file`, not `< file`: the settle and end-condition loops use `jump SELF`.

## What you can control

| Area | Options |
|---|---|
| **Compaction control** | `displacement` (punch moves at a fixed speed with `fix move/mesh`) or `force` (servo punch, `fix mesh/surface/stress/servo`, following a target-force ramp at a set N/s, or a step load) |
| **End condition** | `thickness` (punch face height), `relative_density`, `max_pressure` (mean punch pressure), `max_force` |
| **Dwell** | hold time; in force control `hold_position` (servo frozen) or `hold_force` (constant load, creep) |
| **Unloading** | optional: retract at a set speed (displacement) or ramp the force down (force); the punch release height gives springback |
| **Powder** | target mass, true density, and a size distribution: `mono`, `normal`, `lognormal`, `weibull`, `skewnormal`, `uniform`, `bimodal`, explicit `bins`, or a `measured` cumulative curve (CSV). Any location descriptor (d10/d50/d90, D[1,0], D[3,2], D[4,3]) and the span can be **held exactly** while the shape or the number of classes changes |
| **Contact** | Hertz + tangential history; separate particle-particle and particle-wall friction and restitution (walls are atom type 2); optional rolling friction (epsd2); optional **cohesion** (SJKR / SJKR2) |
| **Output** | thermo interval; particle dumps for fill and compaction (text `custom` or `vtk`) and their fields; mesh VTK with wall stresses; punch force/position history; periodic restarts; **contact-force snapshots** for force-chain analysis |
| **Numerics** | time step as a fraction of the Rayleigh time of the **smallest** particle; neighbor skin as a multiple of r_min |

## Studies, sweeps and post-processing

```bash
diegen sweep studies/which_mean.yaml --check      # list the cases, particle counts and cost
diegen sweep studies/which_mean.yaml              # write studies/which_mean/ (+ manifest.csv, run_all.sh)
cd studies/which_mean && ./run_all.sh -j 4        # run them (LIGGGHTS, MPI_RANKS from local.cfg)
diegen post studies/which_mean --rc-ref "variant=lognormal"   # tables + report.html
```

A sweep combines a base config with overrides, named variants, a grid and replicates. A variant
can be the **monosized equivalent** of another, sized by any of its means. `diegen post` computes,
for each run, pressure at set relative densities, Kawakita and Heckel parameters, and springback.
It averages over replicates and computes relative compressibility (RC) against a reference. With
`--contacts` it also analyses the force network: coordination and load share by size class, the
strong network, fabric, and force chains. Details and the example studies are in
[docs/studies.md](docs/studies.md).

Every field, its units and its default are in [`src/diegen/config.py`](src/diegen/config.py).
A config only needs the values you change. `diegen new my_case.yaml` writes a full default.

## Example configs

| Config | What it shows |
|---|---|
| `reference_normal_300mg.yaml` | The uploaded case: same 9 size classes, 300 mg, displacement to relative density 0.70 |
| `mono_pressure_unload.yaml` | Monosized, displacement to 100 kPa, dwell, unload (springback), lower die-wall friction |
| `lognormal_force_ramp.yaml` | Lognormal powder, servo ramp at 500 N/s to 30 N, creep dwell, unloading |
| `lognormal_matched_cohesive.yaml` | Lognormal held at D32 = 300 µm and span 0.8, SJKR cohesion, contact snapshots |
| `smoke_test.yaml`, `smoke_test_force.yaml` | ~900 particles in a small die: **run these first** to check the scripts on your LIGGGHTS build |

## Checks done before anything is written

`diegen` refuses to write a case that LIGGGHTS would reject or that is clearly wrong, and warns about
things worth a look. Examples: the time step against the Rayleigh and Hertz times; the servo speed limit
`vel_max < skin/(2 dt)` (LIGGGHTS errors otherwise); an insertion region too tall for the die; a
punch–die clearance larger than the finest particle (powder escapes); a die/particle ratio below 10;
a punch speed that is not small next to the particle wave speed.

## Output files of a run

* `post_compact/punch_force.txt`: time, punch z, punch force, mean pressure, die force, relative
  density, bed top (and target force in force control), every `history_every` steps
* `post_compact/particles_*.vtk`, `mesh_*.vtk`: open in ParaView. Text `custom` dumps
  (`*.liggghts`) need LPP or a reader plugin.
* `restart/powder_settled.restart`, `powder_compacted.restart`, `powder_unloaded.restart`

## LIGGGHTS version notes

Written against LIGGGHTS-PUBLIC 3.8 (based on LAMMPS 2013). Keyword choices were checked in its source:
`particledistribution/discrete` weights are **mass** fractions; the servo accepts `target_val v_name`
and `fix_modify <id> integrate stop|start`; `quit` takes no argument; equal-style variables have no
`min()/max()` (the scripts use `abs()` forms) and no `$( )`. The servo punch position is read from
`f_punch[9]` (the stress module's reference point, which the servo keeps on its centre of mass); set
`compaction.force.position_index` if your build differs. **The generated scripts have not yet been run**.
Run the smoke-test configs on your build before production runs.

## Repository layout

```
app/dashboard.py          Dash dashboard (figures in app/figures.py)
src/diegen/               config, PSD families + matching, meshes, checks, templates (Jinja2), CLI,
                          sweeps, local settings
src/diegen/post/          post-processing: compressibility metrics, RC, contact network / force chains
studies/                  example sweep files
scripts/                  helpers shared by start/update (.sh and .bat)
configs/                  example cases
reference/original/       the hand-written scripts and die mesh this project started from
docs/                     notes
tests/                    pytest (generator + headless dashboard)
```

## Development

`pytest -q` runs the tests (including the dashboard callbacks, headless); CI runs them and generates every example config on each push.
Change script content in `src/diegen/templates/*.j2`. Per-computer options (paths to tools, ports) go in `local.cfg.example` and are read with
`diegen.localcfg.load()`. Case parameters go in `config.py`,
then `plan.py` (checks), the templates and the dashboard.
