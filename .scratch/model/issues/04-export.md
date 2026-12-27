# Grid export

Status: ready-for-agent
Blocked by: 03

## What to build

Add a flat export payment per kWh and a kW limit on export. The battery never exports to the grid.

## Acceptance criteria

- [x] Surplus solar is exported and paid at the flat rate
- [x] Export never exceeds the kW limit
- [x] No battery energy is exported
- [x] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
