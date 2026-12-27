# Annual saving for one size

Status: ready-for-agent
Blocked by: model/06

## What to build

Start the study as a module that uses the model. For one solar and battery size, give the capital cost, and the year 1 import cost, export income and annual saving against the baseline. Set up the default home and the editable cost rates from the spec.

## Acceptance criteria

- [ ] Capital cost is the fixed install cost plus the rate per unit, with no fixed cost for a part of size zero
- [ ] The bill is import cost less export income, with no battery wear cost in it
- [ ] The baseline is the same home with no solar or battery, its EV still charged in the cheapest overnight slots
- [ ] With nothing given, the home is the spec's default home: 6 kWh of EV charging a day and no export payment
- [ ] Cost rates and home parameters can be changed
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
