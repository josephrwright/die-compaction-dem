# Review of the original scripts

Files: `reference/original/in.powder_fill_die_writerestart_distro2`, `reference/original/in.compact_die`,
`reference/original/die.stl` (10 mm radius × 40 mm open cylinder, flat bottom at z = 0, 48 facets around).
These are the issues the generator fixes. The first one would stop the pair from working together.

1. **Part 2 cannot run on part 1's output.** Part 2 sizes the compaction with the monosized values
   `rP = 0.5 mm`, `rhoP = 1500` (`Vsolid = nPart·4/3·π·rP³`), but part 1 inserts 13,781 particles of
   ~150 µm radius from the distribution block. Part 2 therefore thinks the solid volume is ~37× too
   large. Its target height for relative density 0.70 is ~32.8 mm, above the punch start (~11 mm).
   The script then hits its "bed already denser than rdTarget" branch and quits.
   *Fix:* solid volume from `mass(all)/rho`; bed top from the real largest radius; one config for both parts.
2. **Number fractions given to a mass-based distribution.** `particledistribution/discrete` weights
   are mass fractions in LIGGGHTS (only `.../numberbased` takes number fractions). The comment says
   number fractions. With this very narrow PSD (span 0.009) the error is negligible. For a wide
   distribution it would badly skew the count toward fines or coarse particles.
   *Fix:* the generator converts to mass fractions.
3. **Time step from the wrong particle.** dt is 5 % of the Rayleigh time of a 0.5 mm particle
   (2.4e-6 s). The smallest particle actually inserted has r = 149 µm, so dt is ~17 % of its Rayleigh
   time, and `check/timestep/gran` (10 % limit) will warn. *Fix:* dt from the smallest particle.
4. **Two densities.** `rhoP = 1500` (used for nPart, dt and part 2) vs `psd_rho = 1540` (used for the
   particles). *Fix:* one density.
5. **Misleading printout.** Part 1 prints "Particles to add: 1273" (from the 1000 mg monosized
   calculation) but inserts 13,781 (300 mg). *Fix:* the numbers printed are the numbers inserted.
6. **`quit 1` is illegal in LIGGGHTS 3.8.** `Input::quit()` rejects any argument. The error branch
   in part 2 would stop with "Illegal quit command" rather than the intended message. *Fix:* `quit`.
7. **Insertion region radius 6 mm in a 10 mm die.** The region sat in the middle of the die, so the
   bed starts as a heap. *Fix:* the region spans the die minus the largest radius. Its height follows
   from the requested solid fraction.
8. **10 mm approach gap at 0.05 m/s.** That is 0.2 s (~270,000 steps at the corrected dt) of the punch
   moving through empty space before touching a ~1 mm bed. *Fix:* default gap 5 × d_max; still configurable.
9. **Same wall/gran fix ID with a different mesh count after restart.** Part 2 re-creates `diewall`
   with two meshes while the restart holds its one-mesh state. *Fix:* part 2 uses a new ID (`cwalls`).
10. **Large neighbor skin for small particles.** 1–2 mm skin with 0.3 mm particles makes very large
    neighbor lists. *Fix:* skin = 1 × r_min by default.
