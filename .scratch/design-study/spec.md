# Design study spec

## Financial modelling

Costs and rates are editable placeholders, not researched values.

- **Capital cost**: a fixed install cost when the size is above zero, plus a rate per unit. Solar £1,500 + £900 per kW; battery £1,000 + £400 per kWh. Installed prices including VAT, paid in cash.
- **Horizon**: N years, default and maximum 15. Nothing is replaced within it, and equipment has no residual value at the end.
- **Projection**: solve one year, then project it. Import and export prices rise 2% a year; savings fall 1% a year with equipment degradation.
- **Baseline**: the same home with no solar or battery, its EV still charged in the cheapest overnight slots.
- **Bill**: import cost minus export income. The battery wear cost steers the optimiser only and is left out of the bill.
- **Metrics**: capital cost, import cost, export income, annual saving against the baseline, payback (undiscounted), IRR, net savings over N years, and NPV at a 4% discount rate. Where a size never pays back or has no meaningful IRR, say so in place of a number.

## Design study views

Solar 0-10 kW and battery 0-20 kWh, in steps of 1. Show every metric across both sizes (heatmaps), plus line charts that hold one size fixed and vary the other. Present the information and leave the choice of size to the user: no size is marked as best.
