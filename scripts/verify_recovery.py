"""Prove recovery after remote commit and before local acknowledgement."""

import argparse
import json
from pathlib import Path

from scripts.lab import Lab, add_arguments
from scripts.synthetic import write_csv


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    args = parser.parse_args()
    with Lab(args) as lab:
        source = Path(lab.state.name) / "synthetic.csv"
        write_csv(source, 500, lab.tag)
        lab.env["RECOVERY_SOURCE"] = str(source)
        crash = """
import os
from checkpoint import Journal
from main import main
original=Journal.finish
def fail(self, import_id, number, state, **kwargs):
    if state == 'confirmed': os._exit(73)
    return original(self, import_id, number, state, **kwargs)
Journal.finish=fail
main(['import', '--file', os.environ['RECOVERY_SOURCE']])
"""
        result = lab.cli(code=crash)
        check(result.returncode == 73, "Expected hard process exit at acknowledgement boundary")
        listing = lab.cli("list")
        check(listing.returncode == 0, "Cannot read durable journal")
        import_id = json.loads(listing.stdout)[0]["id"]
        before = json.loads(lab.cli("status", import_id).stdout)
        check(before["batch_details"][0]["state"] == "sending", "Checkpoint must remain sending")
        check(
            lab.counts() == {"feedbacks": 100, "keys": 1},
            "First batch must have committed remotely",
        )
        key = before["batch_details"][0]["idempotency_key"]
        resumed = lab.cli("resume", import_id)
        check(resumed.returncode == 0, "Resume failed")
        after = json.loads(resumed.stdout)
        check(after["confirmed"] == 500, "Expected 500 confirmed records")
        check(after["batch_details"][0]["idempotency_key"] == key, "Replay changed key")
        check(after["batch_details"][0]["attempts"] == 2, "First batch must be replayed once")
        check(lab.counts() == {"feedbacks": 500, "keys": 5}, "Recovery duplicated data")
        completed = lab.cli("resume", import_id, env={**lab.env, "PIN_API_PASSWORD": ""})
        check(completed.returncode == 0, "Completed resume must be a no-op")
        duplicate = lab.cli("import", "--file", str(source))
        check(duplicate.returncode == 1, "Duplicate file should require an explicit override")
        report = {
            "result": "passed",
            "scenario": "hard-exit-after-remote-commit",
            "records": 500,
            "batches": 5,
            "first_batch_dispatches": 2,
            "duplicate_records": 0,
            "completed_resume_noop": True,
            "duplicate_file_rejected": True,
        }
        (lab.output / "recovery.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report))


if __name__ == "__main__":
    main()
