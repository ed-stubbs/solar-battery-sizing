# One day: home load, import tariff, grid-charged battery

Status: ready-for-agent

## What to build

The smallest end-to-end slice of the model (spec: `.scratch/model/spec.md`): one day in 30-minute steps, a home load, an import price per step and a battery that charges from the grid. Parameters in; power flows and import cost out. Built with `linopy`, solved with HiGHS.

This is the first code in the repo, so it also sets up the package, the `linopy` and `highspy` dependencies and `tests/integration/`.

The battery has 90% round-trip efficiency, charge and discharge power of 0.5 kW per kWh of capacity, never exports to the grid, and ends the day at the charge level it started with.

## Acceptance criteria

- [ ] A home using 4.5 kWh, all while import costs 30p/kWh, with a cheaper 9p period and a large enough battery and no wear cost, buys 5 kWh at 9p: import cost £0.45
- [ ] Energy balances in every step and the battery's power and capacity limits hold
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
