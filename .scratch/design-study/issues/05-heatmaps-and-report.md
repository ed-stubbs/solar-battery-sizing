# Heatmaps and HTML report

Status: ready-for-agent
Blocked by: 04

## What to build

Show every metric across both sizes as a Plotly heatmap, and add a script that runs the study and writes the figures to one HTML file. Figures come from functions the frontend can call; only the script writes files.

## Acceptance criteria

- [ ] There is one heatmap per metric, with solar and battery size on the axes and units labelled
- [ ] Sizes that never pay back or have no IRR say so, and are not drawn as zero
- [ ] No size is marked as best
- [ ] One command writes the HTML report, and the README says how to run it
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
