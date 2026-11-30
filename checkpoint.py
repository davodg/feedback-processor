"""Local durable import journal. SQLite commits precede every remote write."""

import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

from processor import Processor

MAPPING_VERSION = "csv-feedback-v1"
OPERATION = "feedback:batch-create:v1"
# Leave five minutes for clock skew, login and bounded retries before server TTL.
SAFE_REPLAY_SECONDS = 24 * 60 * 60 - 5 * 60


class CheckpointError(ValueError):
    pass


class Journal:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.directory.stat().st_mode & 0o077:
            raise CheckpointError(
                "Journal directory must be private (chmod 700); it stores feedback payloads"
            )
        self.db = sqlite3.connect(self.directory / "imports.sqlite3", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        if self.db.execute("PRAGMA user_version").fetchone()[0] not in (0, 1):
            self.db.close()
            raise CheckpointError("Unsupported journal schema version")
        os.chmod(self.directory / "imports.sqlite3", 0o600)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS imports (
                id TEXT PRIMARY KEY, source TEXT NOT NULL, file_hash TEXT NOT NULL,
                api_url TEXT NOT NULL, username TEXT NOT NULL, principal TEXT,
                mapping_version TEXT NOT NULL, operation TEXT NOT NULL,
                batch_size INTEGER NOT NULL, created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS batches (
                import_id TEXT NOT NULL REFERENCES imports(id), number INTEGER NOT NULL,
                key TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, payload_hash TEXT NOT NULL,
                source_lines TEXT NOT NULL, item_count INTEGER NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
                first_attempt REAL, updated_at REAL, response TEXT, error TEXT,
                PRIMARY KEY(import_id, number),
                CHECK(state IN ('pending','sending','unknown','confirmed','rejected','blocked','reconciled'))
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, import_id TEXT NOT NULL, batch_number INTEGER,
                at REAL NOT NULL, kind TEXT NOT NULL, detail TEXT
            );
        """)

        self.db.execute("PRAGMA user_version=1")

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")

    @contextmanager
    def lock(self, import_id):
        import_id = str(UUID(import_id))
        path = self.directory / f"{import_id}.lock"
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise CheckpointError("This import is already running in another process") from None
            yield
        finally:
            os.close(fd)  # OS also releases the lock on crashes; do not unlink lock files.

    def event(self, import_id, number, kind, detail=None):
        self.db.execute(
            "INSERT INTO events(import_id,batch_number,at,kind,detail) VALUES (?,?,?,?,?)",
            (import_id, number, time.time(), kind, detail),
        )

    def prepare(self, source, config, *, new_import=False):
        # Freeze the source before hashing/parsing; later changes cannot affect resume.
        with tempfile.NamedTemporaryFile(dir=self.directory, suffix=".csv") as snapshot:
            digest = hashlib.sha256()
            with open(source, "rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
                    snapshot.write(chunk)
            snapshot.flush()
            file_hash = digest.hexdigest()
            with self.transaction():
                existing = self.db.execute(
                    """SELECT id FROM imports WHERE file_hash=? AND api_url=? AND username=?
                                             ORDER BY created_at DESC LIMIT 1""",
                    (file_hash, config.pin_api_url, config.username),
                ).fetchone()
                if existing and not new_import:
                    raise CheckpointError(
                        f"File already registered as import {existing['id']}; use status/resume. "
                        "Use --new-import only for an intentional duplicate import."
                    )
                import_id = str(uuid4())
                self.db.execute(
                    "INSERT INTO imports VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        import_id,
                        str(Path(source).resolve()),
                        file_hash,
                        config.pin_api_url,
                        config.username,
                        None,
                        MAPPING_VERSION,
                        OPERATION,
                        config.batch_size,
                        time.time(),
                    ),
                )
                rows, number = [], 0
                for line, item in Processor().iter_feedback(snapshot.name):
                    rows.append((line, item))
                    if len(rows) == config.batch_size:
                        number += 1
                        self._save_batch(import_id, number, rows)
                        rows = []
                if rows:
                    number += 1
                    self._save_batch(import_id, number, rows)
                if not number:
                    raise CheckpointError("CSV contains no feedback records")
                self.event(import_id, None, "prepared")
            return import_id

    def _save_batch(self, import_id, number, rows):
        payload = json.dumps(
            [item for _, item in rows], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        self.db.execute(
            """INSERT INTO batches(import_id,number,key,payload,payload_hash,source_lines,item_count)
                           VALUES (?,?,?,?,?,?,?)""",
            (
                import_id,
                number,
                str(uuid4()),
                payload,
                hashlib.sha256(payload.encode()).hexdigest(),
                json.dumps([line for line, _ in rows]),
                len(rows),
            ),
        )

    def get(self, import_id):
        row = self.db.execute("SELECT * FROM imports WHERE id=?", (import_id,)).fetchone()
        if not row:
            raise CheckpointError("Import not found in this journal")
        return row

    def batches(self, import_id):
        self.get(import_id)
        return self.db.execute(
            """SELECT number,key,source_lines,item_count,state,attempts,first_attempt,error,response
                                  FROM batches WHERE import_id=? ORDER BY number""",
            (import_id,),
        ).fetchall()

    def bind_principal(self, import_id, principal):
        with self.transaction():
            old = self.get(import_id)["principal"]
            if old and old != principal:
                raise CheckpointError(
                    "Authenticated user ID differs from the original import; replay is unsafe"
                )
            self.db.execute("UPDATE imports SET principal=? WHERE id=?", (principal, import_id))

    def begin_attempt(self, import_id, number):
        with self.transaction():
            self.db.execute(
                """UPDATE batches SET state='sending', attempts=attempts+1,
                               first_attempt=COALESCE(first_attempt,?), updated_at=?, error=NULL
                               WHERE import_id=? AND number=?""",
                (time.time(), time.time(), import_id, number),
            )
            self.event(import_id, number, "sending")

    def finish(self, import_id, number, state, *, response=None, error=None):
        with self.transaction():
            self.db.execute(
                "UPDATE batches SET state=?,response=?,error=?,updated_at=? WHERE import_id=? AND number=?",
                (
                    state,
                    json.dumps(response) if response is not None else None,
                    error,
                    time.time(),
                    import_id,
                    number,
                ),
            )
            self.event(import_id, number, state, error)

    def report(self, import_id):
        info = self.get(import_id)
        rows = self.batches(import_id)
        complete = all(r["state"] in ("confirmed", "reconciled") for r in rows)
        confirmed = sum(r["item_count"] for r in rows if r["state"] in ("confirmed", "reconciled"))
        total = sum(r["item_count"] for r in rows)
        return {
            "import_id": import_id,
            "status": "completed" if complete else "incomplete",
            "total": total,
            "confirmed": confirmed,
            "unconfirmed": total - confirmed,
            "batches": len(rows),
            "mapping_version": info["mapping_version"],
            "file_hash": info["file_hash"],
            "batch_details": [
                {
                    "number": r["number"],
                    "state": r["state"],
                    "attempts": r["attempts"],
                    "idempotency_key": r["key"],
                    "source_lines": json.loads(r["source_lines"]),
                    "first_attempt": r["first_attempt"],
                    "error": r["error"],
                    "response": json.loads(r["response"]) if r["response"] else None,
                }
                for r in rows
            ],
        }
