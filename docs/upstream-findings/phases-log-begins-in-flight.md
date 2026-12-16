# Upstream finding: a log that begins in flight is filed as a ground session

**Where:** `slingology_eis/phases.py`, `detect_phases()`, at main `fc20886`. The state machine
starts in PRE_START, and PRE_START has a single exit (line 305): `r > 500` → ENGINE_START.
ENGINE_START's only exit to WARMUP (line 320) needs `r < 3000 and v < 30`, which never holds
in flight. `_estimate_field_elevation()` also has no ground rows before climb-out in such a log,
so it falls back to the first altitude (line 150): the altitude the log began at.

**Formats:** all of them. Examples of a log that starts airborne:

- a Dynon SkyView log continued in a `-PART_nn` file;
- a display restarted in flight;
- a G3X or AXIS log trimmed or cut at the start.

## What happens

The log never reaches an airborne phase, so `classify_for_auto_exclusion()` returns
`("ground_session", "no airborne phase detected")`. The scan skips the flight automatically
(Spec 02 §5.11.2). It only appears in the Skipped panel.

## Reproduction

- **Dynon:** `tests/unit/test_dynon_loader.py::test_a_log_that_begins_in_flight` (strict xfail
  on the `dynon` branch) starts a synthetic leg in level flight at 100 kt. Phases come out as
  ENGINE_START, WARMUP, TAXI, SHUTDOWN, and the result is `ground_session`.
- **G3X:** the synthetic flight from `tests/unit/test_server.py::_flying_log_bytes()`, cut to
  start at row 100 (in the climb), stays ENGINE_START throughout and is also `ground_session`.

## Effect

A real flight drops out of the flight list, along with its exceedances and trends, without the
pilot doing anything.

In the fork's Dynon logs (27 flights, 144 power cycles) no session starts airborne, so nothing
there is affected today.

## Suggested fix (not applied; `phases.py` is upstream's)

1. In PRE_START, when the first readings are clearly airborne (e.g. rpm > 2000, IAS > 50 kt and,
   with a GPS fix, ground speed > 35 kt), enter CLIMB, CRUISE or DESCENT by vertical speed.
2. Set the field reference to unknown (NaN, so every height test compares false) until the
   existing on-ground test finds a field and resets it, as it already does after a landing.

This changes phase output only for logs that begin in flight. It should go through
`notebooks/06_phase_regression.py --save before` / `--compare before` on the real G3X and AXIS
logs.
