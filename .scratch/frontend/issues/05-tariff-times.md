# 05: Tariff times, with EV charging following the cheap period

**What to build:** The user moves the cheap and peak periods, and the EV charges within the cheap period. See `.scratch/frontend/spec.md`.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] Start and end of the cheap and peak periods, on the half hour, starting at 23:00-07:00 and 16:00-19:00
- [ ] The day rate applies the rest of the time
- [ ] Either period may run past midnight; overlapping periods are rejected with an error
- [ ] The model takes the EV charging window as an input, 23:00-07:00 by default
- [ ] The app sets the EV window to the cheap period; an EV need that does not fit is rejected with an error
- [ ] The HTML report is unchanged
