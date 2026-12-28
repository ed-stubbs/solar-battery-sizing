# Frontend spec

A Streamlit app, running locally, started with `uv run solar-battery-app`. It drives the model and the design study as libraries. It has two pages: one size (the main page) and the size grid.

## Inputs

In a sidebar shared by both pages, with a "Reset to defaults" button. A change on one page holds on the other.

| Group | Inputs | Starts at |
|---|---|---|
| Sizes | Solar 0-10 kW and battery 0-30 kWh, in steps of 1 | 4 kW, 13 kWh |
| Tariff prices | Cheap, day and peak import price | £0.09, £0.35, £0.35 per kWh |
| Tariff times | Start and end of the cheap period and of the peak period | cheap 00:30-05:30, peak 16:00-19:00 |
| Export | Price and power limit | £0 per kWh, 3.68 kW |
| Home use | kWh per year, without EV charging | the supplied profile's total, about 7,481 |
| EV | kWh per day | 6 |
| Costs and finance | Solar and battery install prices and per-unit rates, price rise, savings degradation, discount rate, horizon (a slider, 1-15 years) | the design study's defaults |

- There are three import rates: cheap, peak, and the day rate the rest of the time. Period times are on the half hour, either period may run past midnight, and overlapping periods are rejected.
- Load and solar profiles are the supplied CSV files. The app has no upload. Home load can be scaled by its yearly total: every half hour of every season changes in the same proportion.
- Battery power limits, wear cost and EV charger power stay at the model's defaults.
- The only comparison is with the baseline: there is no pinning or saving of scenarios.
- Invalid inputs show an error that says what to change, in place of results.

## One size page

Re-solves on every change.

- **Money figures**: every metric in the design study spec, saying so where a size never pays back or has no IRR.
- **Baseline comparison**: year 1 import cost, export income and bill for the chosen size next to the baseline's, and the annual saving.
- **Power flows**: one day, with a season picker, as two panels sharing the time axis. The top one stacks where power comes from (solar, battery discharge, grid import) above zero and where it goes (home, EV, battery charge, export, unused solar) below zero. Solar above zero is all that is generated. The bottom one shows the battery's charge level, with the import price on a second axis.
- **Cumulative savings**: by year over the horizon, against the capital cost.

## Size grid page

- A "Run study" button, with a progress bar, studies the full range of sizes using the current inputs. It takes about 15 s on an Apple M2.
- Shows the same heatmaps and line charts as the HTML report.
- Above the charts, the same ranking table as the HTML report, with the behaviour that the design study spec gives it, so that the two rank and limit alike. Money is written as elsewhere in the app.
- What the reader ranks by and limits is kept when the other page is shown and when the study is run again.
- The chosen size is marked on the heatmaps, and each line chart starts by holding the other chosen size fixed. No size is marked as best.
- Results stay up, marked as out of date, once an input they depend on changes. Changing the chosen size does not make them out of date.

## Changes to the model and study

- The EV charging window becomes a model input, 00:30-05:30 by default. The app sets it to the cheap period. An EV need that does not fit in the window is rejected.
- The study also returns the baseline's year 1 figures, and reports progress through the grid.
- The charts can mark a size and choose which size a line chart holds fixed at the start.
- The HTML report was unchanged by the app. It has since gained the ranking table.

## Tests

Integration tests drive the app through Streamlit's `AppTest`, with the real solver and CSV files.
