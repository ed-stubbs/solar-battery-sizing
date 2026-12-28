# Coding standards

## Checks

All of these pass before a change is finished. The tests of the report's ranking
table need a browser, installed once with `uv run playwright install chromium`.

```bash
uv run ruff format --check
uv run ruff check
uv run ty check
uv run pytest
```

Fix what ruff and ty report. A `# noqa` or `# ty: ignore` names the rule it silences and says why.

## Types

- Annotate the parameters and return type of every function, tests included.
- Avoid `Any`. Where an untyped library forces it, keep it at the boundary with that library.

## Test-driven development

Work in red, green, refactor: write one failing test, watch it fail for the expected reason, write the least code that passes it, then tidy with the tests green. A bug fix starts with a test that reproduces the bug.

## Tests

### Integration tests (`tests/integration/`)

Required: every behaviour in a spec has one.

- Drive the code through its public interface, as the study and the frontend do.
- Use the real solver and real CSV reading. No mocks of our own code.
- Keep inputs small and hand-checkable, so the expected value can be worked out independently of the code.

### Unit tests (`tests/unit/`)

A tool for development: write as many as help you build the thing.

- **Keep** a unit test that guards something important which an integration test would not catch or would not explain, such as a tricky calculation or an edge case.
- **Delete** a unit test that pins down how the code is built, so that a refactor with unchanged behaviour breaks it. Delete it rather than contort the code around it.

Before deleting one that covers required behaviour, check an integration test covers that behaviour.

### Assertions

- Compare floats with a tolerance (`pytest.approx`).
- An optimisation can have several equally cheap schedules. Assert what every optimal answer shares (cost, energy balance, limits), not one particular schedule, unless the inputs make it unique.

## Design

- The model is a library: parameters in, results out. It does no printing and no UI work, and depends on neither the study nor the frontend.
- Put the unit in the name of a physical or money quantity: `capacity_kwh`, `charge_kw`, `price_gbp_per_kwh`.
- Name domain concepts as `CONTEXT.md` defines them.
