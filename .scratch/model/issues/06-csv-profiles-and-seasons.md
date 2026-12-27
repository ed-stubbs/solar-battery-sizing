# CSV profiles and seasonal days weighted into a year

Status: ready-for-agent
Blocked by: 05

## What to build

Read home load and solar from editable CSV files holding made-up profiles. Solve one example day per season, each on its own, and weight each by the days in its season to give a year. Set the default tariff: a cheap overnight rate, a day rate and an evening peak.

## Acceptance criteria

- [ ] Changing a CSV file changes the results
- [ ] Each season's day starts and ends at the same battery charge level
- [ ] Yearly totals equal the day totals weighted by days in each season
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
