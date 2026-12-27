# Solar and battery sizing

A small optimisation model of domestic power use, used to size a home solar and
battery system.

## Design study report

```bash
uv run solar-battery-report
```

This studies the default home for solar 0-10 kW and battery 0-20 kWh, in steps of
1, and writes a heatmap of every metric to `report.html`. It takes about 45 s on an
Apple M2. Open the file in a browser; it works offline.

Name another file as an argument, or give other sizes:

```bash
uv run solar-battery-report small.html --solar-kwp 0 4 8 --battery-kwh 0 5 10
```

Costs and rates are placeholders, not researched values.
