import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from processor import Processor
from scripts.benchmark import measure, percentile
from scripts.lab import Lab
from scripts.synthetic import feedback, write_csv


class TestPortfolioTools(unittest.TestCase):
    def test_synthetic_csv_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.csv"
            write_csv(path, 101)
            items = Processor().process_csv(path)
            self.assertEqual(len(items), 101)
            self.assertEqual(items[0]["email"], feedback(0)["email"])
            self.assertEqual(items[100]["enps"], 1)

    def test_percentile_nearest_rank(self):
        self.assertEqual(percentile([4, 1, 2, 3], 0.50), 2)
        self.assertEqual(percentile([4, 1, 2, 3], 0.95), 4)

    def test_lab_keeps_virtualenv_executable_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "system-python"
            target.touch()
            executable = root / "venv-python"
            executable.symlink_to(target)
            args = argparse.Namespace(api_root=root, api_python=executable, output=root)
            with (
                patch.dict(
                    "os.environ",
                    {
                        "DB_HOST": "127.0.0.1",
                        "DB_NAME": "pin_test_lab",
                        "DB_PORT": "5432",
                        "DB_USER": "test",
                        "DB_PASSWORD": "test",
                    },
                ),
                patch("scripts.lab.socket.socket") as socket,
            ):
                socket.return_value.__enter__.return_value.getsockname.return_value = (
                    "127.0.0.1",
                    12345,
                )
                lab = Lab(args)
                try:
                    self.assertEqual(lab.api_python, str(executable))
                finally:
                    lab.state.cleanup()

    def test_lab_rejects_non_test_database(self):
        with tempfile.TemporaryDirectory() as directory:
            args = argparse.Namespace(
                api_root=Path(directory), api_python=None, output=Path(directory)
            )
            with patch.dict("os.environ", {"DB_HOST": "127.0.0.1", "DB_NAME": "production"}):
                with self.assertRaises(ValueError):
                    Lab(args)


class TestBenchmark(unittest.IsolatedAsyncioTestCase):
    async def test_partial_final_batch_and_counts(self):
        chunks = []

        def handler(request):
            import json

            items = json.loads(request.content)["items"]
            chunks.append(len(items))
            return httpx.Response(200, json={"meta": {"created": len(items)}})

        client = httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handler))
        with patch("scripts.benchmark.httpx.AsyncClient", return_value=client):
            result = await measure("http://test", "token", [{}] * 101, "batch_concurrent")
        self.assertEqual(sorted(chunks), [1, 100])
        self.assertEqual(result["requests"], 2)
        self.assertEqual(result["records"], 101)
