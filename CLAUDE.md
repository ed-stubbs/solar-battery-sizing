## Project

A small optimisation model of domestic power use (UK home, GBP), used to size a home solar + battery system. Three stages, each built on the one before:

1. **Model**: optimise power flows in one home. Before working on it, read `.scratch/model/spec.md`.
2. **Design study**: compare solar and battery sizes. Before working on it, or on any cost or financial metric, read `.scratch/design-study/spec.md`.
3. **Frontend**: Streamlit, running locally; change parameters and see results update live.

The study and the frontend both drive the model, so keep it callable as a library (parameters in, results out) and small enough to re-solve live.

## Coding standards

Before writing or reviewing code or tests, read `CODING_STANDARDS.md`.

## Agent skills

### Issue tracker

Issues and specs are local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `CONTEXT.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
