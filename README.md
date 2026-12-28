# Solar and battery sizing

A small optimisation model of domestic power use, used to size a home solar and
battery system.

## App

```bash
uv run solar-battery-app
```

This starts a local web app and opens it in a browser. Choose a solar and battery
size in the sidebar to see its money figures, its year 1 against the same home
with no solar or battery, a day of its power flows in any season, and its savings
building up against what it cost. The sidebar also sets the import and export
prices, the times of the cheap and peak periods, the yearly home use (not counting
the EV), the EV charging (done in the
cheap period), and the costs and finance rates. These start at the defaults.

The Size grid page compares every size under those inputs. "Run study" shows the
same ranking table and charts as the report below, with the chosen size outlined. Changing anything
while it runs stops it. The results stay up, marked as out of date once an input
they depend on changes.

## Design study report

```bash
uv run solar-battery-report
```

This studies the default home for solar 0-10 kW and battery 0-30 kWh, in steps of
1, and writes `report.html`. It states the finance assumptions, then shows a
heatmap of every metric across both sizes and line charts of every metric against
each size, with a menu to choose the size held fixed. Above the charts, a table
shortlists sizes: rank them by any figure, hold others to limits and see the top
few. The most important charts come first:
NPV and payback, then costs and savings, other returns, how each size matters, and
an appendix.
It takes about 15 s on an Apple M2. Open the file in a browser; it works offline.

Name another file as an argument, or give other sizes:

```bash
uv run solar-battery-report small.html --solar-kwp 0 4 8 --battery-kwh 0 5 10
```

Costs and rates are placeholders, not researched values.

## Solar data

The supplied solar profile is each season's average day in 2025, for panels facing
west at a 35° tilt with 10% system losses. It is adapted from
[Renewables.ninja](https://www.renewables.ninja/) (hourly, averaged by season and
interpolated to half-hourly), licensed
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), so not for
commercial use. Reference: <https://doi.org/10.1016/j.energy.2016.08.060>.

## Splitting metered use into house and EV

```bash
uv run python -m solar_battery_sizing.usage
```

This reads `usage_data/consumption.parquet` (columns `start` and `consumption_kwh`,
half-hourly) and writes `usage_data/consumption_split.parquet`, adding `house_kwh`
and `ev_kwh`. The meter cannot tell the two apart, so this is an estimate: see the
rules in `usage.py`. The `usage_data/` folder is not committed.
