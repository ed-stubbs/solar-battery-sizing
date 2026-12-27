# Every size in the grid

Status: ready-for-agent
Blocked by: 03

## What to build

Give every metric for each solar size from 0 to 10 kW and battery size from 0 to 20 kWh, in steps of 1.

One size-year takes about 0.9 s to solve (measured 2026-12-27), so the 231 sizes take about 3.5 minutes one after another. Solve the baseline once. The frontend will want this faster, so measure the full run and record the time under `## Comments`.

## Acceptance criteria

- [ ] Every size has every metric, matching what the same size gives on its own
- [ ] The baseline is solved once for the whole grid
- [ ] No size is marked as best
- [ ] Tests use a small grid; the ranges and step can be given
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass

## Comments

2026-12-27: the full default grid (231 sizes, one baseline) took 43 s on an Apple M2, one size after another, with the default home. That is about 0.2 s a size, well under the 0.9 s first measured.
