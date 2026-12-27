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

From the review of 04 (export). Both limits in `solve_day` are worked out from the home load alone, so EV charging has to be added to them:

- The export cap is solar beyond the home load. Unchanged, the battery could charge the EV while solar is sold, where early solar overlaps the charging window. The EV charge is chosen by the optimiser, so it cannot simply be subtracted from a fixed bound.
- The import bound used where export pays more than import is home load plus battery charge limit. Without the EV charger's power it would cap import, or make the day infeasible.
