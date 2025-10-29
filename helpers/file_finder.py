import requests
from typing import Optional
from config import Config
import os
import glob
from urllib.parse import urlparse
import boto3



class FileFinder(object):
    def __init__(self, *, file_name: str = "data.csv", search_dir: str = ".") -> None:
        self.config = Config()
        self.file_name = file_name
        self.search_dir = search_dir

    def search_file_locally(self) -> Optional[str]:
        candidate = os.path.join(self.search_dir, self.file_name)
        if os.path.exists(candidate):
            return candidate

        pattern = os.path.join(self.search_dir, "*.csv")
        for path in glob.glob(pattern):
            if os.path.isfile(path):
                return path
        return None

    def download_file_from_source(self, *, dest_path: Optional[str] = None) -> str:

        source = self.config.s3_source
        if not source:
            raise ValueError("No S3 source configured in S3_SOURCE")

        dest = dest_path or os.path.join(self.search_dir, self.file_name)
        parsed = urlparse(source)
        scheme = parsed.scheme

        if scheme == "s3":
            bucket = parsed.netloc
            key = parsed.path.lstrip("/")
            s3_client = boto3.client("s3")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            s3_client.download_file(bucket, key, dest)
        else:
            response = requests.get(source, stream=True)
            response.raise_for_status()
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        return dest
