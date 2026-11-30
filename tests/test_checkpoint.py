import base64
import json
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from uuid import uuid4

import httpx

from checkpoint import SAFE_REPLAY_SECONDS, CheckpointError, Journal
from importer import execute, reconcile
from services.pin_api import ApiError, PinApi
from tests.test_feedback_processor import ROOT, batch_response, config


class TestJournal(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.journal = Journal(self.directory.name)
        self.addCleanup(self.journal.close)
        self.config = config()
        self.config.state_dir = self.directory.name
        self.import_id = self.journal.prepare(ROOT / "data.csv", self.config)
        self.principal = str(uuid4())
        self.api = mock.MagicMock()
        self.api.identity.return_value = self.principal
        self.api.send_batch.side_effect = lambda items, **kwargs: batch_response(len(items))
        self.factory = mock.MagicMock()
        self.factory.return_value.__enter__.return_value = self.api

    def run_import(self):
        return execute(self.journal, self.import_id, self.config, api_factory=self.factory)

    def test_failure_resume_preserves_key_payload_and_skips_confirmed(self):
        original = self.journal.db.execute(
            "SELECT payload,key FROM batches WHERE import_id=? AND number=2", (self.import_id,)
        ).fetchone()
        self.api.send_batch.side_effect = [batch_response(100), ApiError("lost response")]
        report = self.run_import()
        self.assertEqual(report["confirmed"], 100)
        self.assertEqual(report["batch_details"][1]["state"], "unknown")
        self.config.batch_size = 1  # Resume must use the original boundaries.
        self.api.send_batch.reset_mock()
        self.api.send_batch.side_effect = lambda items, **kwargs: batch_response(len(items))
        self.assertEqual(self.run_import()["confirmed"], 500)
        self.assertEqual(self.api.send_batch.call_count, 4)
        first = self.api.send_batch.call_args_list[0]
        self.assertEqual(first.kwargs["key"], original["key"])
        self.assertEqual(first.args[0], json.loads(original["payload"]))
        self.api.send_batch.reset_mock()
        self.assertEqual(self.run_import()["status"], "completed")
        self.api.send_batch.assert_not_called()

    def test_crash_after_commit_before_checkpoint_replays_saved_key(self):
        remote = {}

        def send(items, *, key, **kwargs):
            remote.setdefault(key, batch_response(len(items)))
            return remote[key]

        self.api.send_batch.side_effect = send
        with mock.patch.object(self.journal, "finish", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                self.run_import()
        self.assertEqual(self.journal.batches(self.import_id)[0]["state"], "sending")
        self.assertEqual(self.run_import()["confirmed"], 500)
        self.assertEqual(len(remote), 5)
        self.assertEqual(self.api.send_batch.call_count, 6)

    def test_expired_unknown_is_blocked_without_network(self):
        self.journal.begin_attempt(self.import_id, 1)
        self.journal.db.execute(
            "UPDATE batches SET first_attempt=? WHERE import_id=? AND number=1",
            (time.time() - SAFE_REPLAY_SECONDS - 1, self.import_id),
        )
        self.assertEqual(self.run_import()["batch_details"][0]["state"], "blocked")
        self.factory.assert_not_called()

    def test_old_pending_is_safe_to_send(self):
        self.journal.db.execute("UPDATE imports SET created_at=?", (time.time() - 3 * 86400,))
        self.assertEqual(self.run_import()["confirmed"], 500)

    def test_reject_identity_and_destination_changes(self):
        self.journal.bind_principal(self.import_id, str(uuid4()))
        with self.assertRaisesRegex(CheckpointError, "user ID"):
            self.run_import()
        self.api.send_batch.assert_not_called()
        self.config.pin_api_url = "http://other"
        with self.assertRaisesRegex(CheckpointError, "origin"):
            self.run_import()

    def test_checksum_tampering_blocks_send(self):
        self.journal.db.execute(
            "UPDATE batches SET payload='[]' WHERE import_id=? AND number=1", (self.import_id,)
        )
        self.assertEqual(self.run_import()["batch_details"][0]["state"], "blocked")
        self.factory.assert_not_called()

    def test_duplicate_file_requires_explicit_new_import(self):
        with self.assertRaisesRegex(CheckpointError, self.import_id):
            self.journal.prepare(ROOT / "data.csv", self.config)
        second = self.journal.prepare(ROOT / "data.csv", self.config, new_import=True)
        self.assertNotEqual(second, self.import_id)

    def test_process_lock_and_crash_release(self):
        script = """
import sys
from checkpoint import Journal, CheckpointError
j=Journal(sys.argv[1])
try:
    with j.lock(sys.argv[2]): print('acquired')
except CheckpointError:
    print('locked')
finally: j.close()
"""
        with self.journal.lock(self.import_id):
            result = subprocess.run(
                [sys.executable, "-c", script, self.directory.name, self.import_id],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.stdout.strip(), "locked", result.stderr)
        result = subprocess.run(
            [sys.executable, "-c", script, self.directory.name, self.import_id],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.stdout.strip(), "acquired")

    def test_manual_reconciliation_does_not_resend(self):
        self.journal.begin_attempt(self.import_id, 1)
        self.journal.finish(self.import_id, 1, "blocked", error="expired")
        reconcile(
            self.journal,
            self.import_id,
            1,
            batch_response(100),
            "Verified IDs against the database",
        )
        self.assertEqual(self.run_import()["confirmed"], 500)
        self.assertEqual(self.api.send_batch.call_count, 4)
        self.assertEqual(self.journal.batches(self.import_id)[0]["state"], "reconciled")

    def test_journal_survives_process_restart_and_source_disappearance(self):
        snapshot = self.journal.batches(self.import_id)
        other = Journal(self.directory.name)
        try:
            self.assertEqual(other.report(self.import_id)["total"], 500)
            self.assertEqual(
                [r["key"] for r in other.batches(self.import_id)], [r["key"] for r in snapshot]
            )
            other.db.execute(
                "UPDATE imports SET source='/missing/file.csv' WHERE id=?", (self.import_id,)
            )
        finally:
            other.close()
        self.assertEqual(self.run_import()["confirmed"], 500)


class TestIdentityAndDeadline(unittest.TestCase):
    def test_subject_binding_detects_recreated_account_on_refresh(self):
        ids = [str(uuid4()), str(uuid4())]

        def handler(request):
            token = (
                "header."
                + base64.urlsafe_b64encode(json.dumps({"sub": ids.pop(0)}).encode())
                .decode()
                .rstrip("=")
                + ".signature"
            )
            return httpx.Response(
                200, json={"access_token": token, "expires_in": 900, "token_type": "bearer"}
            )

        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
            api = PinApi(config(), client=client)
            api.identity()
            api.token_expires = 0
            with self.assertRaisesRegex(ApiError, "user ID changed"):
                api.identity()

    def test_deadline_prevents_remote_replay(self):
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(200)

        with httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler)) as client:
            api = PinApi(config(), client=client)
            api.token, api.token_expires = "existing", float("inf")
            with self.assertRaisesRegex(ApiError, "expired"):
                api.send_batch([{}], key="original", not_after=time.time() - 1)
        self.assertEqual(requests, [])
