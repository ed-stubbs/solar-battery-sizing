# Solar generation

Status: ready-for-agent
Blocked by: 02

## What to build

Add a solar profile, scaled by solar size. Solar can supply the load or charge the battery.

## Acceptance criteria

- [ ] Solar supplying the load reduces grid import by the matching amount
- [ ] Surplus solar can charge the battery, including with grid charging off
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
