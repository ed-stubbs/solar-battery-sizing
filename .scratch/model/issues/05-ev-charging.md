# EV charging

Status: ready-for-agent
Blocked by: 04

## What to build

Add a fixed kWh of EV charging per day, met in full. The optimiser chooses when to charge between 23:00 and 07:00, at up to 7 kW.

## Acceptance criteria

- [ ] The full daily kWh is delivered, only between 23:00 and 07:00, at no more than 7 kW
- [ ] Charging goes to the cheapest steps in that window
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass

## Comments

From the review of 04 (export): where export pays more than import, `solve_day` bounds import by home load plus battery charge limit. Add the EV charger's power to that bound, or it will cap import or make the day infeasible.
