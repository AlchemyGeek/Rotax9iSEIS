# Upstream finding: phase detection reads a missing altitude as 0 ft

**Where:** `slingology_eis/phases.py`, `detect_phases()`, at main `fc20886`. Line 225 smooths
`df["baro_alt_ft"].fillna(0)`, and line 260 measures height above the reference field as
`a = baro.iloc[i] - field_ref`.

**Formats:** all of them. The code does not depend on the log source. It shows up wherever a
`baro_alt_ft` gap survives the loader: a G3X row with a blank altitude, an AXIS or Dynon gap
longer than the 5 s that `_resample_1hz` fills.

## What happens

A row without an altitude becomes 0 ft MSL, so its height above the field is minus the field
elevation, and every "low" test passes on that row:

- DESCENT → APPROACH at `a < 1500 and v < 100` (line 405)
- CRUISE → APPROACH at `a < 1000 and v < 85` (line 395)
- the LANDING_ROLL tests `a < 100` / `a < 50`

Smoothing (a 5-row median) absorbs one or two missing rows. A longer gap puts the aircraft on
the ground for as long as it lasts.

## Reproduction

`tests/unit/test_dynon_loader.py::test_a_long_altitude_hole_in_the_descent_moves_no_phase`
(strict xfail on the `dynon` branch). It uses a synthetic leg from a 100 ft field: climb to
3,100 ft, cruise at 100 kt, descend at 95 kt and 500 ft/min. Pressure altitude is blank for 40 s,
starting about 2,600 ft above the field.

| | first APPROACH row | phase runs after cruise |
|---|---|---|
| without the gap | 978 | DESCENT, APPROACH, LANDING_ROLL |
| with the gap | 847, the gap's first row (131 s early) | DESCENT, APPROACH, DESCENT, APPROACH, LANDING_ROLL |

The same gap in level flight at 100 kt moves nothing, because the CRUISE test also needs
`v < 85`.

## Effect

- Phase boundaries move, and a spurious APPROACH → DESCENT → APPROACH appears.
- Per-phase measurements and limits that depend on phase change with them.
- No flight is lost.

In the fork's Dynon logs (27 flights) no airborne row lacks pressure altitude, so nothing there
is affected today.

## Suggested fix (not applied; `phases.py` is upstream's)

For the altitude only, hold the last reading across a gap instead of reading it as 0:
`df["baro_alt_ft"].ffill().bfill()`. A log with no altitude at all would still need today's
zeros, or the height tests switched off.

This changes phase output only for flights with altitude gaps. It should go through
`notebooks/06_phase_regression.py --save before` / `--compare before` on the real G3X and AXIS
logs.
