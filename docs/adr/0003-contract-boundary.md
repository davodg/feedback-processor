# ADR 0003: Independent client with executable contract verification

Status: Accepted

## Context

The processor and API have independent environments. Importing the API's Python
models directly would couple deployment to its repository and dependencies.

## Decision

Keep a local Pydantic transport model, mock HTTP behavior in unit tests, and verify
normalized data against the real API model in a separate interpreter. CI pins an
API commit and runs a recovery scenario against that API and PostgreSQL.

## Consequences

The processor runs without an API source checkout. Model duplication is deliberate
and can drift; changes to API constraints must update the local model and tests.
The fixture contract test checks representative data, not every possible schema
input. The integration pin must be advanced explicitly with evidence. A generated
OpenAPI client may become useful if the consumed API surface grows.
