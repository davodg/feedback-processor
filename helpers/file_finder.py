import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import boto3
import httpx

from config import Config


class FileFinder:
    def __init__(self, *, file_name="data.csv", search_dir="."):
        self.config = Config()
        self.file_name = file_name
        self.search_dir = search_dir

    def search_file_locally(self):
        candidate = Path(self.search_dir) / self.file_name
        return str(candidate) if candidate.is_file() else None

    def download_file_from_source(self, *, dest_path=None):
        source = self.config.s3_source
        if not source:
            raise ValueError("No local file or S3_SOURCE configured")
        parsed = urlparse(source)
        if parsed.scheme not in ("s3", "http", "https") or not parsed.netloc:
            raise ValueError("S3_SOURCE must be an s3:// or HTTP(S) URL")
        dest = Path(dest_path) if dest_path else Path(self.search_dir) / self.file_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=dest.parent, suffix=".part")
        os.close(fd)
        try:
            if parsed.scheme == "s3":
                from botocore.config import Config as S3Config

                boto3.client(
                    "s3",
                    config=S3Config(
                        connect_timeout=5, read_timeout=30, retries={"max_attempts": 3}
                    ),
                ).download_file(parsed.netloc, parsed.path.lstrip("/"), temporary)
            else:
                with httpx.stream("GET", source, timeout=30, follow_redirects=True) as response:
                    response.raise_for_status()
                    with open(temporary, "wb") as output:
                        for chunk in response.iter_bytes():
                            output.write(chunk)
            os.replace(temporary, dest)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return str(dest)
