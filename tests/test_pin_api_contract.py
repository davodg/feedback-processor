"""Optional cross-repository contract check, in a separate interpreter."""

import json
import os
import subprocess
import unittest
from pathlib import Path

from processor import Processor


@unittest.skipUnless(os.getenv("PIN_API_PYTHON"), "set PIN_API_PYTHON to pin-api virtualenv Python")
class TestPinApiContract(unittest.TestCase):
    def test_all_dataset_records_match_current_api_contract(self):
        root = Path(__file__).resolve().parents[1]
        api_root = Path(os.getenv("PIN_API_ROOT", str(root.parent / "pin-api")))
        items = Processor().process_csv(root / "data.csv")
        script = """
import json, sys
sys.path.insert(0, sys.argv[1])
from app.models.employee_feedback import FeedbackBatchCreate
items = json.load(sys.stdin)
for offset in range(0, len(items), 100):
    FeedbackBatchCreate.model_validate({'items': items[offset:offset+100]})
print(len(items))
"""
        result = subprocess.run(
            [os.environ["PIN_API_PYTHON"], "-c", script, str(api_root)],
            input=json.dumps(items),
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, "API contract validation failed")
        self.assertEqual(result.stdout.strip(), "500")
