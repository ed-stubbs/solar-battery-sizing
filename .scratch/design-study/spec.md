# Design study spec

## Default home

The supplied load and solar profiles, the default tariff, 10.4 kWh of EV charging a day and no export payment. All editable.

## Financial modelling

Costs and rates are editable placeholders, not researched values.

- **Capital cost**: a fixed install cost when the size is above zero, plus a rate per unit. Solar £1,000 + £500 per kW; battery £1,500 + £400 per kWh. Installed prices including VAT, paid in cash.
- **Horizon**: N years, default and maximum 15. Nothing is replaced within it, and equipment has no residual value at the end.
- **Projection**: solve one year, then project it. Import and export prices rise 7% a year; savings fall 1% a year with equipment degradation.
- **Baseline**: the same home with no solar or battery, its EV still charged in the cheapest overnight slots.
- **Bill**: import cost minus export income. The battery wear cost steers the optimiser only and is left out of the bill.
- **Timing**: capital cost is paid at the start and each year's saving arrives at its end. Year 1 is at the solved prices, with no price rise or degradation yet.
- **Metrics**: capital cost, import cost, export income, annual saving against the baseline, payback (undiscounted), IRR, net savings over N years, and NPV at a 4% discount rate. Import cost, export income and annual saving are year 1 figures. Net savings is the savings over N years less the capital cost. Payback counts part years, taking each year's saving as spread evenly. A size never pays back if it has not done so within N years, and has no meaningful IRR if its capital cost or savings are zero; say so in place of a number.

## Design study views

Solar 0-10 kW and battery 0-30 kWh, in steps of 1. Show every metric across both sizes (heatmaps), plus line charts that hold one size fixed and vary the other. Present the information and leave the choice of size to the user: no size is marked as best.

Charts are Plotly figures, so the frontend can reuse them, and a script writes them all to one HTML file.

The HTML file also opens with a ranking table, above the charts, to shortlist sizes:

- The reader ranks the sizes by either size or any metric, and sees the top 5, 10 or 20, starting with the top 10 by NPV. Choosing what to rank by puts the better end first (the smaller, for a size or a cost), and the order can be reversed.
- The reader adds and removes limits, each holding a size or a metric to at most or at least a value. A blank limit does nothing.
- The columns keep one order, whatever the ranking: the two sizes, then the metrics.
- A size with no value (never pays back, no IRR) ranks last in either order and meets no limit on that metric. Equal sizes rank cheapest first.
- The size with no solar or battery is left out.
