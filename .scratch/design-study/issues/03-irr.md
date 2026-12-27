# IRR

Status: ready-for-agent
Blocked by: 02

## What to build

Add the IRR of a size: the discount rate at which its NPV over the horizon is zero.

## Acceptance criteria

- [ ] NPV at the reported IRR is zero
- [ ] A size that loses money over the horizon, but saves something, has a negative IRR
- [ ] A size whose capital cost or savings are zero says it has no IRR in place of a number
- [ ] Integration tests written first, and all checks in `CODING_STANDARDS.md` pass
