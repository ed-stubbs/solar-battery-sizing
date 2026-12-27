# 02: App shows the money figures for one size

**What to build:** `uv run solar-battery-app` opens a local Streamlit app. The user changes the solar and battery size in the sidebar and every metric for that size updates. See `.scratch/frontend/spec.md`.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `uv run solar-battery-app` starts the app
- [ ] Solar 0-10 kW and battery 0-20 kWh, in steps of 1, starting at 4 kW and 5 kWh
- [ ] Every metric in the design study spec is shown, saying so where a size never pays back or has no IRR
- [ ] Results re-solve on every change
- [ ] "Reset to defaults" restores the starting inputs
- [ ] Integration tests drive the app with `AppTest`, using the real solver and CSV files
