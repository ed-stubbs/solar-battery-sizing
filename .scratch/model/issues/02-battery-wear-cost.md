# Battery wear cost

Status: ready-for-agent
Blocked by: 01

## What to build

Add a small wear cost per kWh cycled, which steers the optimiser.

## Acceptance criteria

- [x] The battery does not cycle when the price difference is too small to cover losses and wear
- [x] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
