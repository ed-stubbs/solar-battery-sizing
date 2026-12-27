# Line charts holding one size fixed

Status: ready-for-agent
Blocked by: 05

## What to build

Add line charts to the report that hold one size fixed and vary the other, for every metric.

## Acceptance criteria

- [ ] Each metric can be seen against solar size at a fixed battery size, and against battery size at a fixed solar size
- [ ] The reader can choose the fixed size
- [ ] Missing payback or IRR shows as a gap with its reason, not as zero
- [ ] The charts are in the HTML report
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
