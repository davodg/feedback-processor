"""Deterministic fictional fixtures; no employee data is needed for demonstrations."""

import argparse
import csv
from pathlib import Path

from models.employee_feedback import COLUMN_MAP


def feedback(index: int, tag: str = "demo") -> dict:
    return {
        "name": f"Synthetic Employee {index:06d}",
        "email": f"employee-{index:06d}@{tag}.example.com",
        "corporate_email": f"employee-{index:06d}@{tag}.example.com",
        "department": "Engineering",
        "location": "Remote",
        "company_tenure": "1 year",
        "gender": "Not specified",
        "generation": "Not specified",
        "response_date": "2025-01-20",
        "interest_in_position": 5,
        "contribution": 5,
        "learning_and_development": 5,
        "feedback": 5,
        "manager_interaction": 5,
        "opportunity_clarity": 5,
        "permanence_expectation": 5,
        "enps": index % 11,
    }


def write_csv(path: Path, rows: int, tag: str = "demo") -> None:
    if rows < 1:
        raise ValueError("rows must be positive")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(COLUMN_MAP.values()), delimiter=";")
        writer.writeheader()
        for index in range(rows):
            item = feedback(index, tag)
            writer.writerow({column: item.get(field, "") for field, column in COLUMN_MAP.items()})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("artifacts/synthetic.csv"))
    parser.add_argument("--rows", type=int, default=500)
    args = parser.parse_args()
    write_csv(args.output, args.rows)
    print(f"Generated {args.rows} fictional records in {args.output}")


if __name__ == "__main__":
    main()
