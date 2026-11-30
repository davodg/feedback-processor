import argparse
import json
import sqlite3
import sys
from pathlib import Path

import httpx
from botocore.exceptions import BotoCoreError, ClientError

from checkpoint import Journal
from config import Config
from helpers.file_finder import FileFinder
from importer import execute, reconcile
from services.pin_api import ApiError, PinApi


def run(file_path, config, *, api_factory=PinApi, new_import=False):
    journal = Journal(config.state_dir)
    try:
        import_id = journal.prepare(file_path, config, new_import=new_import)
        print(json.dumps({"import_id": import_id, "status": "prepared"}), file=sys.stderr)
        report = execute(journal, import_id, config, api_factory=api_factory)
        completed = report["status"] == "completed"
        print(json.dumps(report), file=sys.stdout if completed else sys.stderr)
        return 0 if completed else 1
    finally:
        journal.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Durable, resumable feedback imports.")
    parser.add_argument("--state-dir", help="Local journal directory (default PROCESSOR_STATE_DIR)")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("import")
    create.add_argument("--file")
    create.add_argument(
        "--new-import",
        action="store_true",
        help="Explicitly allow importing an already registered file again",
    )
    resume = sub.add_parser("resume")
    resume.add_argument("import_id")
    status = sub.add_parser("status")
    status.add_argument("import_id")
    sub.add_parser("list")
    resolve = sub.add_parser(
        "reconcile", help="Record operator-verified remote success; does not send feedback"
    )
    resolve.add_argument("import_id")
    resolve.add_argument("--batch", type=int, required=True)
    resolve.add_argument("--response-file", required=True)
    resolve.add_argument("--note", required=True)
    arguments = list(sys.argv[1:] if argv is None else argv)
    # Preserve the previous invocation while documenting the new explicit commands.
    if not arguments or arguments[0] == "--file":
        arguments.insert(0, "import")
    args = parser.parse_args(arguments)
    journal = None
    try:
        config = Config()
        if args.state_dir:
            config.state_dir = args.state_dir
        if args.command == "import":
            config.validate_credentials()
            finder = FileFinder()
            source = args.file or finder.search_file_locally() or finder.download_file_from_source()
            return run(source, config, new_import=args.new_import)
        journal = Journal(config.state_dir)
        if args.command == "list":
            print(
                json.dumps(
                    [
                        dict(r)
                        for r in journal.db.execute(
                            "SELECT id,file_hash,created_at FROM imports ORDER BY created_at DESC"
                        )
                    ]
                )
            )
            return 0
        if args.command == "status":
            report = journal.report(args.import_id)
        elif args.command == "reconcile":
            response = json.loads(Path(args.response_file).read_text())
            report = reconcile(journal, args.import_id, args.batch, response, args.note)
        else:
            report = execute(journal, args.import_id, config)
        print(json.dumps(report))
        return (
            0 if args.command in ("status", "reconcile") or report["status"] == "completed" else 1
        )
    except KeyboardInterrupt:
        print(
            json.dumps(
                {"status": "interrupted", "message": "Use list/status/resume with the same journal"}
            ),
            file=sys.stderr,
        )
        return 130
    except (
        ValueError,
        OSError,
        httpx.HTTPError,
        ApiError,
        BotoCoreError,
        ClientError,
        sqlite3.Error,
    ) as exc:
        message = str(exc) if isinstance(exc, (ValueError, ApiError)) else type(exc).__name__
        print(json.dumps({"status": "failed", "error": message}), file=sys.stderr)
        return 1
    finally:
        if journal is not None:
            journal.close()


if __name__ == "__main__":
    sys.exit(main())
