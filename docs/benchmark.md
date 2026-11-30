# Benchmark methodology

Run `make benchmark`, then `make lab-down`. The command uses fictional records and
an isolated API worker and PostgreSQL database. Defaults: 500 rows, three measured
repetitions per mode, a 100-row warm-up per mode, randomized mode order with seed 42.

| Mode | Items/request | Maximum concurrent requests |
| --- | ---: | ---: |
| single | 1 | 1 |
| batch | 100 | 1 |
| batch_concurrent | 100 | 4 |

Each mode uses a pooled HTTPX async client and unique idempotency keys. Authentication,
warm-up and cleanup are outside the measured interval. Wall time includes dispatch
and responses. Request p50/p95 use nearest-rank latency measured after acquiring the
semaphore; queue wait is excluded. With five requests per run, p95 is effectively
the maximum, not a statistically robust tail estimate.

Any HTTP error, incomplete batch count or incorrect final database count fails the
run. There are no retries. JSON retains every measured run, platform, Python and
HTTPX versions, CPU count, API/processor revisions and processor dirty status.
The Markdown summary reports median records/second across repetitions.

This measures **HTTP ingestion transport**, excluding CSV normalization, local
validation, journal writes and authentication. The production importer remains
sequential. Four concurrent batches are an experiment, not a shipped setting.
Results depend on hardware, database storage, network and payload shape. Loopback
measurements are not production capacity claims. Five batches are too few to
characterize sustained load; increase rows/repetitions for further investigation.

Outputs: `artifacts/benchmark.json` and `artifacts/benchmark.md`. CI correctness does
not depend on a timing threshold. Local runs use the selected API checkout; match
the CI commit in [development instructions](DEVELOPMENT.md) for comparison.

## Recorded local baseline (2026-11-30)

[Raw measurements](../benchmarks/local-baseline.json), on macOS/ARM64 with Docker
PostgreSQL 16.6 and tmpfs storage, 500 rows and three repetitions:

| Mode | Median records/s | Requests/run |
| --- | ---: | ---: |
| Single | 141.2 | 500 |
| Batch of 100 | 911.0 | 5 |
| Batch of 100, concurrency 4 | 1460.0 | 5 |

These numbers describe this local run only. The raw report marks the processor
working tree as uncommitted and includes a source fingerprint; it is not evidence
of a published release or a hosted CI execution. The separate
[recovery report](../benchmarks/recovery.json) verifies 500 records without duplication
after a hard process exit at the acknowledgement boundary.
