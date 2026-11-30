# Feedback processor

**English** | [Português (Brasil)](README.pt-BR.md)

Validate employee feedback CSV files and import them into the current `pin-api`
using authenticated, idempotent batches with a durable local journal. Python 3.11+
and a POSIX system (Linux/macOS) are required for process locks.

## Engineering evidence

Start with [architecture and guarantees](docs/architecture.md), then reproduce the
[crash recovery demo and quality checks](docs/DEVELOPMENT.md).

- GitHub Actions: lint, formatting, incremental typing, Python 3.11/3.12 tests and an 80% coverage floor.
- Real PostgreSQL integration against a pinned `pin-api` commit: hard crash after remote commit, resume with the original key, and database count verification.
- [Benchmark methodology](docs/benchmark.md): individual requests, batches and an experimental bounded-concurrency comparison; raw results are generated locally.
- [Architecture decisions](docs/adr/0001-bounded-batches.md) document alternatives and limitations.

```sh
make setup
make check
make test
# Prepare the sibling API environment first; see development instructions.
make integration
make benchmark
make lab-down
```


## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Configure `.env`:

| Variable | Purpose / default |
| --- | --- |
| `PIN_API_URL` | API origin, e.g. `http://localhost:5001`, without `/api/v1` |
| `PIN_API_USERNAME` / `PIN_API_PASSWORD` | Credentials of an active `admin` account |
| `BATCH_SIZE` | Items per transaction, 1–100; default 100 |
| `HTTP_MAX_ATTEMPTS` | Attempts per HTTP operation, 1–10; default 4 |
| `PROCESSOR_USER_AGENT` | Default `feedback-processor/2.0` |
| `PROCESSOR_STATE_DIR` | Private local journal directory; default `.processor-state` |
| `S3_SOURCE` | Optional `s3://bucket/key` or HTTP(S) download URL |

The legacy `PIN_API_HOST=http://localhost:5001/api/v1` setting is also accepted
when `PIN_API_URL` is absent. Login always uses `/auth/token` at the API origin.
Never commit real credentials. Use HTTPS outside local development and fictional
feedback in public demos. S3 uses the standard boto3 credential chain.

Prepare `pin-api` separately: apply its migrations through `0004`, configure its
JWT secret, and create an account using `python -m app.create_user --username
importer --role admin` in that project's environment. There are no runtime imports
from the `pin-api` repository.

## Run

```bash
python main.py import --file data.csv
```

Without `--file`, the processor looks for `./data.csv`, then downloads `S3_SOURCE`.
It does not select unrelated CSV files. Downloads use a temporary file and replace
the destination only after completion.

The source is semicolon-delimited UTF-8 (a BOM is accepted). The mapper uses the
Portuguese column names in the supplied `data.csv`:

- Required columns must exist; required values must pass Pydantic validation.
- `DD/MM/YYYY` dates are converted to `YYYY-MM-DD`; ISO dates are accepted.
- Scores must contain integers. Fractions, booleans and `NaN` are not coerced.
- Optional blank values become JSON `null`; telephone numbers remain strings.
- `id` is never sent. Source columns `cargo`, `funcao`, and other unmapped columns
  are ignored. An absent optional column, such as `celular`, becomes `null`.
- Missing/duplicate headers, malformed rows, invalid emails and invalid dates
  stop the import with a source line and validation field/type, without logging values.

A private temporary snapshot freezes the source while it is hashed and validated.
All normalized batches, source line numbers and keys are then committed to SQLite
**before any API request**. Invalid input rolls back preparation and creates no
remote records. Payloads are prepared and sent in bounded batches; disk space is
required for the snapshot and persistent journal. After preparation, batches are
sent sequentially to `/api/v1/feedback/batch`.
The supplied dataset has 500 records: with the default size, it uses five creation
requests plus authentication.

## Authentication and retries

A shared HTTPX client reuses connections. Tokens are kept in memory and renewed
30 seconds before their reported expiry. A `401` permits at most one reauthentication
within the request's attempt limit. `403`, `409`, and `422` are not retried.

Network failures, timeouts, `429`, `500`, `502`, `503`, and `504` are retried with
bounded exponential backoff and jitter. `Retry-After` supports seconds and HTTP
dates. A wait that exceeds the remaining retry budget stops the operation rather
than retrying early. Each HTTP operation has at most four attempts by default and
a 90-second retry scheduling window, with connect/read timeouts of 5/30 seconds
(capped by the remaining window). These are network inactivity timeouts, not a
hard end-to-end execution deadline; login has its own retry budget.

Every batch gets a key once. The same key and serialized payload are reused across
retries and reauthentication. The response's item count, indexes and UUIDs are
checked before the batch is counted as confirmed.

## Durable imports and resume

```bash
python main.py import --file data.csv
python main.py list
python main.py status <import-id>
python main.py resume <import-id>
```

The original `python main.py --file data.csv` invocation still works. To select
another state directory, place the global option before the command:

```bash
python main.py --state-dir /private/path/import-state resume <import-id>
```

The import ID is printed immediately after preparation. SQLite stores the source
SHA-256, mapping version, operation, original batch size, normalized payloads,
source lines, stable keys, dispatch attempt counts, first-attempt timestamps,
returned IDs and a transition audit log. Each local transition is committed with
`synchronous=FULL`. Passwords and JWTs are never stored.

Before sending, a batch is durably marked `sending`. If the process dies after
remote commit but before saving the reply, it remains `sending`; resume uses the
same payload and key. Confirmed batches are skipped. Changing `BATCH_SIZE` or
editing/deleting the original CSV does not change an existing import. No mapping
is rerun during resume. Payload checksums detect accidental journal corruption.

A process lock prevents concurrent execution of the same import on one machine;
it is released by the OS on process exit, including crashes. Different imports
may run concurrently. Use a local filesystem, not a shared/network directory.
SQLite is a local recovery mechanism, not a distributed job queue.

Resume requires the original API origin and username, and verifies the actual
user UUID from the token returned by the configured API. Recreating an account
with the same username does not make it safe to replay under a different user ID.
The API remains responsible for token verification and authorization. The same
API URL must continue to refer to the same database; restoring/resetting the server
can invalidate replay guarantees even when the URL is unchanged.

Importing identical file bytes again for the same API origin and username is
rejected with the existing import ID. Use `resume`, not another import. An explicit
`import --file data.csv --new-import` permits an intentional new import and can
create duplicates. This fingerprint is not business-level deduplication: edited
files, different accounts, or a deleted journal can bypass it.

## States, expiration and reconciliation

| Batch state | Meaning / resume behavior |
| --- | --- |
| `pending` | Never dispatched; can be sent even if preparation is old |
| `sending` | Dispatch started; a crash may have left its outcome unknown |
| `unknown` | Request failed or response was ambiguous; replay with original key |
| `confirmed` | Validated response saved; skip on resume |
| `rejected` | HTTP 409/422; stop, inspect the contract/key problem |
| `blocked` | Replay window expired, clock moved backwards, or payload checksum failed |
| `reconciled` | Operator explicitly recorded verified remote success; skip |

API keys are retained for 24 hours. For any attempted unresolved batch, automated
replay stops **23 hours 55 minutes after its first local dispatch**, leaving a
five-minute safety margin. Retries never reset this timestamp. A deadline check
also runs before each HTTP attempt. Keep the system clock synchronized; this is a
conservative client-side bound, not a server-backed exactly-once guarantee.

Blocked/rejected batches are never resent automatically. If independent inspection
of the API/database proves a batch succeeded, save its batch response (ordered
`data` entries with `index` and `id`, and `meta.created`) and record the evidence:

```bash
python main.py reconcile <import-id> --batch 2 \
  --response-file verified-response.json --note "Verified IDs against the API database"
python main.py resume <import-id>
```

This command validates response shape and count and records an **operator
assertion** with a note; it does not query the API to verify those IDs and sends no
feedback. Do not use it unless every item is independently confirmed. There is no
force-retry of expired ambiguous batches. If remote absence cannot be established,
keep the batch unresolved. A corrected source should contain only the records
that genuinely need a new import, rather than repeating already confirmed batches.

A batch is atomic; the **whole file is not**. Earlier successful batches remain
stored if a later batch fails. Processing stops at the first remote failure.
Unconfirmed does not mean rejected. Completed resume is a no-op and needs no
credentials or API requests.

## Reports and state protection

Successful import/resume returns exit code `0`; an incomplete or failed execution
returns `1`. Invalid CLI arguments use `2`, and Ctrl-C returns `130`. `status`,
`list`, and a successful reconciliation return `0` even if work remains. JSON
reports include the import ID, totals, batch states, stable keys, source lines,
attempt counts, timestamps, errors and confirmed IDs. API validation indexes map
back to source lines. Attempt counts represent batch dispatches, not internal HTTP
retries. `status` and `list` do not authenticate or send feedback.

The journal contains employee payloads and must be protected. New directories use
mode `700`, and database files use `600`; an existing directory must also be private.
The default `.processor-state/` directory is gitignored. Custom state paths must
also stay out of version control. No automatic deletion is performed, because
losing the journal loses resume and duplicate-file detection. Stop writers before
backing up the entire directory, or use SQLite's backup API; do not copy only the
main database file while WAL writes are active. Reports avoid passwords, tokens and
payload values; keep reconciliation notes free of sensitive data.

[Recovery runbook](docs/operations.md).

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests use HTTPX mock transports and do not need AWS, API credentials or PostgreSQL.
To additionally validate all 500 normalized records against a sibling `pin-api`
checkout, use its Python environment in a separate subprocess:

```bash
PIN_API_PYTHON=../pin-api/.venv/bin/python \
  python -m unittest tests.test_pin_api_contract -v
```

Set `PIN_API_ROOT` if the API checkout is elsewhere. Tests cover mapping, validation,
batch boundaries, failure summaries, token renewal, retries, key preservation,
response validation, interrupted downloads, durable resume, process locks,
identity binding, expiration, corruption detection and reconciliation.

## AI usage

Copilot was used for repetitive tasks. Codex assisted with API compatibility,
validation, batching, retry handling, tests and documentation.
