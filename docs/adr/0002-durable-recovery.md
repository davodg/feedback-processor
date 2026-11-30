# ADR 0002: SQLite journal and bounded replay

Status: Accepted

## Context

A timeout cannot distinguish a rejected request from a committed transaction whose
response was lost. Generating a new key on restart can duplicate records.

## Decision

Persist immutable payloads and random keys before dispatch in SQLite WAL mode with
FULL synchronization. Bind imports to the API origin, username and authenticated
principal. Resume uses the original batches and keys. Block uncertain replay at
23h55, before the server's 24-hour retention boundary. Use POSIX locks for local
mutual exclusion and explicit reconciliation for outcomes requiring investigation.

## Consequences

Restart recovery does not require the original CSV. Losing the journal loses these
guarantees; protect and back it up. This is at-least-once dispatch with time-bounded
deduplication, not permanent business uniqueness. Separate machines are not
coordinated. SQLite avoids another service for a portfolio CLI; a shared durable
store would be needed for distributed workers. JSON checkpoint files were rejected
because atomic updates, audit events and concurrent access would require custom
storage logic.
