# Development and reproducible evidence

Use Python 3.11 or 3.12 on Linux/macOS. The CI integration targets
[`pin-api` at `c413879`](https://github.com/davodg/pin-api/tree/c413879494f11ad09d332482a9b35c1c3f833743),
not a moving branch. Runtime packages retain the constraints in `requirements.txt`;
this is not a fully locked dependency environment. Ruff, mypy and coverage versions
are pinned in `requirements-dev.txt`.

```sh
make setup
make check
make test
```

CI runs formatting, lint, incremental type checking and unit tests on both Python
versions. Coverage includes production modules and branches, with an 80% floor;
tests and lab scripts are excluded. Type checking checks untyped function bodies;
it does not yet enforce annotations on every function.

## Real database recovery test

Install Docker Compose and prepare a sibling API checkout with its own environment:

```sh
git clone https://github.com/davodg/pin-api.git ../pin-api
# For an existing checkout, inspect local changes before changing revisions.
git -C ../pin-api checkout c413879494f11ad09d332482a9b35c1c3f833743
python3 -m venv ../pin-api/.venv
../pin-api/.venv/bin/pip install -r ../pin-api/requirements.txt
make integration
make lab-down
```

`make integration` starts a separate PostgreSQL 16.6 service on loopback port 55439,
with tmpfs storage, test-only credentials and database `pin_test_portfolio`. Override
`PORTFOLIO_DB_PORT` if occupied. This does not use the API's development Compose stack.
The lab applies migrations, creates a temporary admin, launches a single API worker
on an available port and generates fictional feedback. It terminates the worker and
removes its own records and account on exit. Always run `make lab-down` afterwards,
including after a failure; deleting this disposable service discards its database.

The test exits the importer with `os._exit(73)` after the first 100 records commit
remotely but before the local acknowledgement. It verifies:

1. The durable batch remains `sending`, while PostgreSQL contains 100 records.
2. Resume reuses the same key and completes 500 records with five idempotency records.
3. A completed resume works without credentials and performs no writes.
4. Importing the same file again is rejected without an explicit override.

The report is written to `artifacts/recovery.json`. This covers a process crash at
one critical boundary; it does not simulate power loss, disk corruption or every
network failure. Unit tests cover additional error paths. CI performs this same
scenario against its PostgreSQL service and uploads the sanitized report.

## Benchmark

```sh
make benchmark
make lab-down
```

See [methodology](benchmark.md). All generated artifacts are ignored by Git.
Generate a standalone demo CSV with:

```sh
.venv/bin/python -m scripts.synthetic --rows 500 --output artifacts/demo.csv
```

No real employee data or cloud account is needed for these demonstrations.
