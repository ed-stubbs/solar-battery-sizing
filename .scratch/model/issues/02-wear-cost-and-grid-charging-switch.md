# Battery wear cost and grid-charging switch

Status: ready-for-agent
Blocked by: 01

## What to build

Add a small wear cost per kWh cycled, which steers the optimiser, and an on/off switch for charging the battery from the grid.

## Acceptance criteria

- [ ] The battery does not cycle when the price difference is too small to cover losses and wear
- [ ] With grid charging off, no grid energy goes into the battery
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
