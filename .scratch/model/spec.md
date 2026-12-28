# Model spec

## What the model covers

A UK home, priced in GBP. Numbers below are editable placeholders, not researched values.

- **Home load** and **solar**: profiles in editable CSV files. Home load is a real home's average day in each season, in kW, with EV charging estimated and removed; winter has no January data. Solar is each season's average day in 2025 from Renewables.ninja, for west-facing panels at a 35° tilt, interpolated from hourly to half-hourly.
- **EV charging**: a fixed kWh per day, met in full. The optimiser chooses when to charge between 23:00 and 07:00, at up to 7 kW.
- **Battery**: 90% round-trip efficiency; charge and discharge power limits, each 0.5 kW per kWh of capacity unless set; a small wear cost per kWh cycled. It can charge from grid or solar and never exports to the grid.
- **Grid import**: any price per time step, zero or more; negative prices are rejected. Default is a cheap overnight rate, a day rate and an evening peak.
- **Grid export**: flat payment per kWh, with a kW limit on export. Any solar can be exported, with the battery running the home meanwhile if that pays; a time step never both imports and exports.

Battery size and solar size are the design variables of the study.

## Method

- 30-minute time step.
- Where schedules cost the same, EV and battery charging are spread as evenly as possible.
- One example day per season, weighted by the days in that season. Each day is solved on its own, with the battery ending at the charge level it started with.
- The whole day's load and solar are known in advance, so savings are a best case.
- Built and solved with HiGHS (`highspy`).
