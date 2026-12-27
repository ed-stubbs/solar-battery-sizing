# 07: Size grid page

**What to build:** A second page compares the full range of sizes under the user's inputs. See `.scratch/frontend/spec.md`.

**Blocked by:** 04

**Status:** ready-for-agent

- [ ] The sidebar is shared with the one size page, and a change on one page holds on the other
- [ ] "Run study" studies solar 0-10 kW and battery 0-20 kWh with the current inputs, showing a progress bar; the study reports its progress
- [ ] Shows the same heatmaps and line charts as the HTML report
- [ ] The chosen size is marked on the heatmaps, and each line chart starts by holding the other chosen size fixed; no size is marked as best
- [ ] Results stay up, marked as out of date, once an input they depend on changes; changing the chosen size does not
- [ ] The HTML report is unchanged
