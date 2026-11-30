import csv
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from uuid import uuid4

import httpx
from pydantic import ValidationError

from config import Config
from helpers.file_finder import FileFinder
from main import main, run
from models.employee_feedback import EmployeeFeedback
from processor import CsvValidationError, Processor
from services.pin_api import ApiError, PinApi

ROOT = Path(__file__).resolve().parents[1]


def source_row():
    with (ROOT / "data.csv").open() as source:
        return next(csv.DictReader(source, delimiter=";"))


def config():
    with mock.patch.dict(
        os.environ,
        {
            "PIN_API_URL": "http://test",
            "PIN_API_USERNAME": "importer",
            "PIN_API_PASSWORD": "secret",
            "BATCH_SIZE": "100",
            "HTTP_MAX_ATTEMPTS": "4",
        },
    ):
        return Config()


def batch_response(count=1):
    return {
        "data": [{"index": i, "id": str(uuid4())} for i in range(count)],
        "meta": {"created": count},
    }


class TestProcessor(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        patcher = mock.patch.dict(os.environ, {"PROCESSOR_STATE_DIR": temporary.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dataset_and_normalization(self):
        rows = Processor().process_csv(ROOT / "data.csv")
        self.assertEqual(len(rows), 500)
        for row in rows:
            self.assertNotIn("id", row)
            self.assertIsNone(row["phone_number"])
            self.assertRegex(row["response_date"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertIs(type(row["enps"]), int)
        raw = source_row()
        raw["celular"] = "0012345"
        self.assertEqual(EmployeeFeedback(raw).to_dict()["phone_number"], "0012345")

    def test_invalid_values(self):
        for field, value in [
            ("email", "invalid"),
            ("nome", "  "),
            ("eNPS", "8.5"),
            ("eNPS", "NaN"),
            ("Data da Resposta", "31/02/2025"),
        ]:
            raw = source_row()
            raw[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                EmployeeFeedback(raw)

    def test_iso_date_and_empty_optional(self):
        raw = source_row()
        raw["Data da Resposta"] = "2025-01-20"
        raw["[Aberta] eNPS"] = " "
        result = EmployeeFeedback(raw).to_dict()
        self.assertEqual(result["response_date"], "2025-01-20")
        self.assertIsNone(result["enps_comments"])

    def test_invalid_file_never_opens_api(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "data.csv"
            row = source_row()
            with file.open("w", newline="", encoding="utf-8-sig") as output:
                writer = csv.DictWriter(output, fieldnames=list(row), delimiter=";")
                writer.writeheader()
                writer.writerow(row)
                writer.writerow({**row, "email": "bad"})
            factory = mock.MagicMock()
            with self.assertRaisesRegex(CsvValidationError, "line 3: email"):
                run(file, config(), api_factory=factory)
            factory.assert_not_called()

    def test_missing_or_duplicate_headers(self):
        for text in ["nome;email\nA;a@example.com\n", "nome;nome\nA;B\n"]:
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "data.csv"
                file.write_text(text)
                with self.assertRaises(CsvValidationError):
                    Processor().process_csv(file)

    def test_five_batches_and_failure_summary(self):
        api = mock.MagicMock()
        api.identity.return_value = str(uuid4())
        api.send_batch.side_effect = lambda items, **kwargs: batch_response(len(items))
        factory = mock.MagicMock()
        factory.return_value.__enter__.return_value = api
        with mock.patch("sys.stdout", new_callable=io.StringIO) as stdout:
            self.assertEqual(run(ROOT / "data.csv", config(), api_factory=factory), 0)
            self.assertEqual(json.loads(stdout.getvalue())["confirmed"], 500)
        self.assertEqual(api.send_batch.call_count, 5)
        self.assertEqual([len(c.args[0]) for c in api.send_batch.call_args_list], [100] * 5)
        self.assertEqual(len({c.kwargs["key"] for c in api.send_batch.call_args_list}), 5)
        api.send_batch.reset_mock()
        api.send_batch.side_effect = [
            batch_response(100),
            ApiError("rejected", status=422, invalid_items=(2,)),
        ]
        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            self.assertEqual(
                run(ROOT / "data.csv", config(), api_factory=factory, new_import=True), 1
            )
            result = json.loads(stderr.getvalue().splitlines()[-1])
            self.assertEqual(result["confirmed"], 100)
            self.assertIn("[104]", result["batch_details"][1]["error"])
        self.assertEqual(api.send_batch.call_count, 2)

    def test_main_fails_without_credentials(self):
        with (
            mock.patch.dict(os.environ, {"PIN_API_USERNAME": "", "PIN_API_PASSWORD": ""}),
            mock.patch("sys.stderr", new_callable=io.StringIO),
        ):
            self.assertEqual(main(["--file", str(ROOT / "data.csv")]), 1)


class TestApi(unittest.TestCase):
    def api(self, handler):
        client = httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        sleep = mock.Mock()
        return PinApi(config(), client=client, sleep=sleep), sleep

    @staticmethod
    def login():
        return httpx.Response(
            200, json={"access_token": "token", "token_type": "bearer", "expires_in": 900}
        )

    def test_login_retries_retain_body_and_key(self):
        calls = []

        def handler(request):
            if request.url.path == "/auth/token":
                self.assertNotIn("authorization", request.headers)
                return self.login()
            calls.append(request)
            self.assertEqual(request.url.path, "/api/v1/feedback/batch")
            if len(calls) == 1:
                raise httpx.ReadTimeout("lost response", request=request)
            if len(calls) == 2:
                return httpx.Response(503, headers={"Retry-After": "1"})
            return httpx.Response(200, json=batch_response())

        api, sleep = self.api(handler)
        api.send_batch([{"name": "example"}])
        self.assertEqual(len(calls), 3)
        self.assertEqual(len({r.content for r in calls}), 1)
        self.assertEqual(len({r.headers["idempotency-key"] for r in calls}), 1)
        self.assertEqual(calls[0].headers["authorization"], "Bearer token")
        self.assertEqual(sleep.call_args.args, (1,))

    def test_retry_budget_is_finite(self):
        attempts = []

        def handler(request):
            if request.url.path == "/auth/token":
                return self.login()
            attempts.append(request)
            return httpx.Response(500)

        api, _ = self.api(handler)
        with self.assertRaises(ApiError):
            api.send_batch([{}], key="key")
        self.assertEqual(len(attempts), 4)

    def test_nonretryable_statuses(self):
        for status in [403, 409, 422]:
            attempts = []

            def handler(request):
                if request.url.path == "/auth/token":
                    return self.login()
                attempts.append(request)
                return httpx.Response(status, json={"detail": []})

            api, sleep = self.api(handler)
            with self.assertRaises(ApiError) as caught:
                api.send_batch([{}], key="key")
            self.assertEqual(caught.exception.status, status)
            self.assertEqual(len(attempts), 1)
            sleep.assert_not_called()

    def test_401_reauthenticates_only_once(self):
        logins, requests = [], []

        def handler(request):
            if request.url.path == "/auth/token":
                logins.append(request)
                return self.login()
            requests.append(request)
            return httpx.Response(401)

        api, _ = self.api(handler)
        with self.assertRaises(ApiError):
            api.send_batch([{}], key="original")
        self.assertEqual(len(logins), 2)
        self.assertEqual(len(requests), 2)
        self.assertTrue(all(r.headers["idempotency-key"] == "original" for r in requests))

    def test_token_expiration(self):
        logins = []

        def handler(request):
            if request.url.path == "/auth/token":
                logins.append(request)
                return self.login()
            return httpx.Response(200, json=batch_response())

        api, _ = self.api(handler)
        api.clock = mock.Mock(return_value=0)
        api.send_batch([{}])
        api.send_batch([{}])
        self.assertEqual(len(logins), 1)
        api.clock.return_value = 880
        api.send_batch([{}])
        self.assertEqual(len(logins), 2)

    def test_retry_after_over_budget_does_not_retry_early(self):
        def handler(request):
            if request.url.path == "/auth/token":
                return self.login()
            return httpx.Response(429, headers={"Retry-After": "120"})

        api, sleep = self.api(handler)
        with self.assertRaises(ApiError):
            api.send_batch([{}])
        sleep.assert_not_called()

    def test_malformed_response_not_confirmed(self):
        def handler(request):
            if request.url.path == "/auth/token":
                return self.login()
            return httpx.Response(200, json={"data": [], "meta": {"created": 1}})

        api, _ = self.api(handler)
        with self.assertRaisesRegex(ApiError, "outcome may be unknown"):
            api.send_batch([{}])

    def test_legacy_url(self):
        with mock.patch.dict(
            os.environ, {"PIN_API_URL": "", "PIN_API_HOST": "http://localhost:5001/api/v1"}
        ):
            self.assertEqual(Config().pin_api_url, "http://localhost:5001")


class TestFiles(unittest.TestCase):
    def test_unrelated_csv_not_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "other.csv").write_text("unrelated")
            self.assertIsNone(FileFinder(search_dir=directory).search_file_locally())

    def test_failed_download_does_not_replace_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory, "data.csv")
            dest.write_text("original")
            finder = FileFinder(search_dir=directory)
            finder.config.s3_source = "s3://bucket/data.csv"

            def download(bucket, key, target):
                Path(target).write_text("partial")
                raise RuntimeError("interrupted")

            with mock.patch("helpers.file_finder.boto3.client") as client:
                client.return_value.download_file.side_effect = download
                with self.assertRaises(RuntimeError):
                    finder.download_file_from_source()
            self.assertEqual(dest.read_text(), "original")
            self.assertEqual(list(Path(directory).glob("*.part")), [])
