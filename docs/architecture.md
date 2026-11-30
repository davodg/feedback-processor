# Architecture and guarantees

```mermaid
flowchart LR
    CSV[CSV or downloaded snapshot] --> Validation[Mapping and Pydantic validation]
    Validation --> Journal[(SQLite journal)]
    Journal --> Importer[Sequential batch executor]
    Importer --> Client[Authenticated HTTPX client]
    Client --> API[pin-api]
    API --> PG[(PostgreSQL transaction)]
    PG --> Ack[Validated response]
    Ack --> Journal
```

The processor owns input normalization, immutable batch boundaries and recovery.
The API owns authorization, transactional writes and remote idempotency. Local
payload validation improves feedback to the operator; it never replaces server
validation or authorization.

Before any write, the entire input is validated and every batch payload, checksum
and idempotency key is saved. The journal commits `sending` before HTTP dispatch,
then `confirmed` only after validating the response. A crash between remote commit
and local acknowledgement leaves an uncertain outcome. Resume sends the identical
payload with the original key, under the original authenticated user.

This provides at-least-once dispatch and deduplication within the API retention
window. It is not an unconditional exactly-once guarantee. Replay is blocked after
23h55 from the first attempt (API retention: 24 hours), and after a detected clock
rollback. Manual reconciliation requires external evidence and an operator note.

## Deliberate boundaries

- One writer per import, protected by a POSIX process lock. This is a local CLI,
  not a distributed scheduler; separate state directories do not coordinate.
- Batches are atomic remotely; an entire CSV is not. Earlier confirmed batches
  remain committed when a later batch fails.
- The full file is materialized during validation. Very large files need a separate
  design for bounded-memory staging before transmission.
- SQLite holds feedback payloads in plaintext. Permissions restrict access, but
  encryption, retention and backup are deployment responsibilities.
- The normal importer is sequential. Concurrent batching is a benchmark experiment,
  not a production feature or a throughput promise.

Decisions: [batching](adr/0001-bounded-batches.md),
[recovery](adr/0002-durable-recovery.md),
[contract verification](adr/0003-contract-boundary.md).
