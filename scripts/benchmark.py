"""Measure HTTP ingestion transport; excludes CSV parsing and the durable journal."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import random
import statistics
import subprocess
import time
from uuid import uuid4

import httpx

from scripts.lab import ROOT, Lab, add_arguments
from scripts.synthetic import feedback

MODES = {"single": (1, 1), "batch": (100, 1), "batch_concurrent": (100, 4)}


def percentile(values: list[float], fraction: float) -> float:
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


async def measure(url: str, token: str, items: list[dict], mode: str) -> dict:
    size, concurrency = MODES[mode]
    semaphore = asyncio.Semaphore(concurrency)
    durations = []
    async with httpx.AsyncClient(
        base_url=url, timeout=30, headers={"Authorization": f"Bearer {token}"}
    ) as client:

        async def send(chunk: list[dict]) -> None:
            async with semaphore:
                start = time.perf_counter()
                response = await client.post(
                    "/api/v1/feedback" if size == 1 else "/api/v1/feedback/batch",
                    json=chunk[0] if size == 1 else {"items": chunk},
                    headers={"Idempotency-Key": str(uuid4())},
                )
                response.raise_for_status()
                if size > 1 and response.json().get("meta", {}).get("created") != len(chunk):
                    raise RuntimeError("Incomplete batch response")
                durations.append((time.perf_counter() - start) * 1000)

        start = time.perf_counter()
        await asyncio.gather(*(send(items[i : i + size]) for i in range(0, len(items), size)))
        elapsed = time.perf_counter() - start
    return {
        "mode": mode,
        "records": len(items),
        "requests": len(durations),
        "seconds": elapsed,
        "records_per_second": len(items) / elapsed,
        "request_p50_ms": percentile(durations, 0.50),
        "request_p95_ms": percentile(durations, 0.95),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    parser.add_argument("--rows", type=int, default=500)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.rows <= 10000 or not 1 <= args.repeats <= 10:
        parser.error("rows must be 1..10000 and repeats 1..10")
    with Lab(args) as lab:
        token = lab.token()
        items = [feedback(i, lab.tag) for i in range(args.rows)]
        runs = []
        rng = random.Random(42)
        for mode in MODES:
            asyncio.run(measure(lab.url, token, items[:100], mode))
            lab.clear_feedbacks()
        for repeat in range(args.repeats):
            modes = list(MODES)
            rng.shuffle(modes)
            for mode in modes:
                run = asyncio.run(measure(lab.url, token, items, mode))
                if lab.counts()["feedbacks"] != args.rows:
                    raise RuntimeError("Database count differs from submitted records")
                runs.append({"repeat": repeat + 1, **run})
                lab.clear_feedbacks()

        def revision(path):
            return subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=path, text=True
            ).strip()

        report = {
            "scope": "HTTP transport only; no CSV parsing, journal, retries or authentication timing",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "httpx": importlib.metadata.version("httpx"),
            "api_commit": revision(lab.api_root),
            "processor_commit": revision(ROOT),
            "processor_dirty": bool(
                subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)
            ),
            "source_sha256": hashlib.sha256(
                b"".join(
                    str(path.relative_to(ROOT)).encode() + b"\0" + path.read_bytes()
                    for path in sorted(ROOT.rglob("*.py"))
                    if not any(
                        part.startswith(".") or part in ("vendor", "artifacts")
                        for part in path.relative_to(ROOT).parts
                    )
                )
            ).hexdigest(),
            "seed": 42,
            "warmup_records_per_mode": min(100, args.rows),
            "runs": runs,
        }
        (lab.output / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
        lines = [
            "# HTTP transport benchmark",
            "",
            report["scope"],
            "",
            "| Mode | Median records/s | Requests/run |",
            "| --- | ---: | ---: |",
        ]
        for mode in MODES:
            results = [r for r in runs if r["mode"] == mode]
            lines.append(
                f"| {mode} | {statistics.median(r['records_per_second'] for r in results):.1f} | {results[0]['requests']} |"
            )
        (lab.output / "benchmark.md").write_text("\n".join(lines) + "\n")
        print("\n".join(lines))


if __name__ == "__main__":
    main()
