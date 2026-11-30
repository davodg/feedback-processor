import hashlib
import json
import time

from checkpoint import OPERATION, SAFE_REPLAY_SECONDS, CheckpointError
from services.pin_api import ApiError, PinApi, validate_batch_response


def execute(journal, import_id, config, *, api_factory=PinApi):
    with journal.lock(import_id):
        info = journal.get(import_id)
        if info["api_url"] != config.pin_api_url or info["username"] != config.username:
            raise CheckpointError("API origin or username differs from the original import")
        if info["operation"] != OPERATION:
            raise CheckpointError("Unsupported saved API operation")
        if journal.report(import_id)["status"] == "completed":
            return journal.report(import_id)

        # No network is needed to report terminal or expired ambiguous work.
        def next_batch():
            return journal.db.execute(
                "SELECT * FROM batches WHERE import_id=? AND state NOT IN ('confirmed','reconciled') ORDER BY number LIMIT 1",
                (import_id,),
            ).fetchone()

        def check(row):
            if row["state"] in ("rejected", "blocked"):
                return False
            first = row["first_attempt"]
            now = time.time()
            if first is not None and (
                now < max(first, row["updated_at"] or first) or now >= first + SAFE_REPLAY_SECONDS
            ):
                journal.finish(
                    import_id,
                    row["number"],
                    "blocked",
                    error="Replay window expired or clock moved backwards; reconciliation required",
                )
                return False
            if hashlib.sha256(row["payload"].encode()).hexdigest() != row["payload_hash"]:
                journal.finish(
                    import_id, row["number"], "blocked", error="Stored payload checksum mismatch"
                )
                return False
            return True

        if not check(next_batch()):
            return journal.report(import_id)
        config.validate_credentials()
        with api_factory(config) as api:
            journal.bind_principal(import_id, api.identity())
            while row := next_batch():
                if not check(row):
                    break
                journal.begin_attempt(import_id, row["number"])
                # Re-read the persisted timestamp; it is never reset on resume.
                row = next_batch()
                try:
                    response = api.send_batch(
                        json.loads(row["payload"]),
                        key=row["key"],
                        not_after=row["first_attempt"] + SAFE_REPLAY_SECONDS,
                    )
                    validate_batch_response(response, row["item_count"], key=row["key"])
                except ApiError as exc:
                    # A prior attempt may have committed even if this one is rejected.
                    state = "rejected" if exc.status in (409, 422) else "unknown"
                    lines = json.loads(row["source_lines"])
                    invalid = [lines[i] for i in exc.invalid_items if 0 <= i < len(lines)]
                    journal.finish(
                        import_id,
                        row["number"],
                        state,
                        error=f"{exc}; invalid source lines: {invalid}" if invalid else str(exc),
                    )
                    break
                # A crash here leaves 'sending'; resume replays the same key/body.
                journal.finish(import_id, row["number"], "confirmed", response=response)
        return journal.report(import_id)


def reconcile(journal, import_id, number, response, note):
    if not note.strip():
        raise CheckpointError("A reconciliation note is required")
    with journal.lock(import_id):
        row = journal.db.execute(
            "SELECT * FROM batches WHERE import_id=? AND number=?", (import_id, number)
        ).fetchone()
        if row is None or row["state"] not in ("sending", "unknown", "blocked", "rejected"):
            raise CheckpointError("Only unresolved attempted batches can be reconciled")
        validate_batch_response(response, row["item_count"])
        # Explicit operator assertion, not an automatic claim of remote verification.
        journal.finish(
            import_id,
            number,
            "reconciled",
            response=response,
            error="Operator confirmation: " + note,
        )
    return journal.report(import_id)
