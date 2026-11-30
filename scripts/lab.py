"""Launch a disposable API process against an explicitly configured test database."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--api-root", type=Path, default=ROOT.parent / "pin-api")
    parser.add_argument("--api-python", type=Path, help="Defaults to <api-root>/.venv/bin/python")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts")


class Lab:
    def __init__(self, args: argparse.Namespace):
        self.api_root = args.api_root.resolve()
        self.api_python = str((args.api_python or self.api_root / ".venv/bin/python").absolute())
        self.output = args.output.resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        name = os.environ.get("DB_NAME", "")
        host = os.environ.get("DB_HOST", "")
        if not name.startswith("pin_test_") or host not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError(
                "Set DB_NAME=pin_test_* and DB_HOST=127.0.0.1 for a disposable local database"
            )
        if not all(os.environ.get(key) for key in ("DB_PORT", "DB_USER", "DB_PASSWORD")):
            raise ValueError("DB_PORT, DB_USER and DB_PASSWORD are required")
        self.tag = "run-" + uuid4().hex
        self.password = secrets.token_urlsafe(24)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = {
            **os.environ,
            "JWT_SECRET": secrets.token_urlsafe(48),
            "PIN_API_URL": self.url,
            "PIN_API_USERNAME": self.tag,
            "PIN_API_PASSWORD": self.password,
            "BATCH_SIZE": "100",
            "APP_NAME": self.tag,
            "API_ENV": "portfolio-test",
        }
        self.server: subprocess.Popen | None = None
        self.log = None
        self.state = tempfile.TemporaryDirectory(prefix="feedback-portfolio-")
        self.env["PROCESSOR_STATE_DIR"] = self.state.name

    def api_code(self, code: str) -> str:
        result = subprocess.run(
            [self.api_python, "-c", code],
            cwd=self.api_root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode:
            raise RuntimeError("API helper failed; check test database and migrations")
        return result.stdout.strip()

    def __enter__(self):
        try:
            subprocess.run(
                [self.api_python, "-m", "alembic", "upgrade", "head"],
                cwd=self.api_root,
                env=self.env,
                check=True,
                timeout=120,
            )
            self.api_code("""
import asyncio, os
from app.create_user import create_user
asyncio.run(create_user(os.environ['PIN_API_USERNAME'], 'admin', os.environ['PIN_API_PASSWORD']))
""")
            self.log = (self.output / "api.log").open("w")
            self.server = subprocess.Popen(
                [
                    self.api_python,
                    "-m",
                    "uvicorn",
                    "main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                ],
                cwd=self.api_root,
                env=self.env,
                stdout=self.log,
                stderr=self.log,
            )
            with httpx.Client(timeout=2) as client:
                for _ in range(80):
                    if self.server.poll() is not None:
                        raise RuntimeError("Temporary API exited; see artifacts/api.log")
                    try:
                        response = client.get(self.url + "/health")
                        if response.status_code == 200 and response.json().get("app") == self.tag:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("Temporary API did not become healthy")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def cli(self, *arguments: str, code: str | None = None, env: dict | None = None):
        command = (
            [sys.executable, "-c", code]
            if code is not None
            else [sys.executable, "main.py", *arguments]
        )
        return subprocess.run(
            command, cwd=ROOT, env=env or self.env, capture_output=True, text=True, timeout=180
        )

    def token(self) -> str:
        with httpx.Client(timeout=30) as client:
            response = client.post(
                self.url + "/auth/token", json={"username": self.tag, "password": self.password}
            )
            response.raise_for_status()
            return response.json()["access_token"]

    def counts(self) -> dict:
        return json.loads(
            self.api_code("""
import asyncio, json, os
from app.storage.postgres import Postgres
async def check():
    db=Postgres()
    try:
        await db.open()
        feedbacks=await db.query('SELECT count(*) FROM employee_feedback WHERE email LIKE %s', ('%@'+os.environ['PIN_API_USERNAME']+'.example.com',))
        keys=await db.query('SELECT count(*) FROM idempotency_record WHERE user_id IN (SELECT id FROM app_user WHERE username=%s)', (os.environ['PIN_API_USERNAME'],))
        print(json.dumps({'feedbacks':feedbacks[0][0], 'keys':keys[0][0]}))
    finally: await db.close()
asyncio.run(check())
""")
        )

    def clear_feedbacks(self) -> None:
        self.api_code("""
import asyncio, os
from app.storage.postgres import Postgres
async def clear():
    db=Postgres()
    try:
        await db.open()
        await db.execute('DELETE FROM employee_feedback WHERE email LIKE %s', ('%@'+os.environ['PIN_API_USERNAME']+'.example.com',))
        await db.execute('DELETE FROM idempotency_record WHERE user_id IN (SELECT id FROM app_user WHERE username=%s)', (os.environ['PIN_API_USERNAME'],))
    finally: await db.close()
asyncio.run(clear())
""")

    def __exit__(self, *args):
        try:
            if self.server is not None:
                self.server.terminate()
                try:
                    self.server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    self.server.kill()
                    self.server.wait()
            if self.log:
                self.log.close()
            # Remove only this lab's rows. Never truncate a shared table.
            try:
                self.clear_feedbacks()
                self.api_code("""
import asyncio, os
from app.storage.postgres import Postgres
async def clear():
    db=Postgres()
    try:
        await db.open()
        await db.execute('DELETE FROM app_user WHERE username=%s', (os.environ['PIN_API_USERNAME'],))
    finally: await db.close()
asyncio.run(clear())
""")
            except Exception:
                print(
                    "Lab cleanup incomplete; remove the disposable database before another run.",
                    file=sys.stderr,
                )
        finally:
            self.state.cleanup()
