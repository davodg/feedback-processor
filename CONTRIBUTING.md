# Contributing

Follow [development setup](docs/DEVELOPMENT.md). Run `make check` and `make test`.
Changes to payloads, authentication, retries or checkpoints also require
`make integration` against the supported API commit, followed by `make lab-down`.

Explain the observable problem, resulting behavior and validation in a pull request.
Add regression tests at failure boundaries rather than tests that repeat the
implementation. Preserve existing keys, payloads and journal compatibility; a schema
change needs an explicit migration strategy. Update both READMEs when CLI behavior
changes, and add an ADR for changes to guarantees or operational dependencies.

Use fictional examples. Do not commit credentials, imported payloads, journals or
raw logs. Performance claims must include methodology and raw measurements.
