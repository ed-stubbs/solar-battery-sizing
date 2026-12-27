# Projection over the horizon, payback and NPV

Status: ready-for-agent
Blocked by: 01

## What to build

Project the year 1 saving over N years and add net savings, payback and NPV for a size. Prices rise 2% a year, savings fall 1% a year, and the discount rate is 4%, all editable.

## Acceptance criteria

- [ ] Each year's saving applies the price rise and degradation from year 2 onwards
- [ ] The horizon defaults to 15 years and a longer one is rejected
- [ ] Net savings is the savings over N years less the capital cost
- [ ] Payback is undiscounted and counts part years
- [ ] A size that does not pay back within the horizon says so in place of a number
- [ ] NPV discounts each year's saving from the end of that year
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
