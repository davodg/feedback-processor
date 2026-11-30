# ADR 0001: Bounded sequential batches

Status: Accepted

## Context

One request per row repeats HTTP and transaction overhead. The API accepts atomic
batches of at most 100 items. The importer must explain exactly which rows failed.

## Decision

Validate the complete input first, then persist batches of 1–100 items with source
line mappings. Execute batches sequentially with one reused HTTP client.

## Consequences

Fewer requests and straightforward recovery, with bounded remote transactions.
There is no whole-file rollback. Sequential execution can leave capacity unused;
concurrency should be justified by measurements and preserve journal guarantees
before it becomes a runtime option. A queue and workers are deferred until there
is a concrete multi-producer or asynchronous scheduling requirement.
