import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()


class Config:
    def __init__(self):
        # Preserve the old setting while separating the origin from /api/v1.
        configured = (
            os.getenv("PIN_API_URL") or os.getenv("PIN_API_HOST") or "http://localhost:5001"
        )
        self.pin_api_url = configured.rstrip("/").removesuffix("/api/v1")
        parsed = urlsplit(self.pin_api_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError("PIN_API_URL must be an HTTP(S) origin without credentials or a path")
        self.username = os.getenv("PIN_API_USERNAME", "")
        self.password = os.getenv("PIN_API_PASSWORD", "")
        self.processor_user_agent = os.getenv("PROCESSOR_USER_AGENT", "feedback-processor/2.0")
        self.s3_source = os.getenv("S3_SOURCE")
        self.state_dir = os.getenv("PROCESSOR_STATE_DIR", ".processor-state")
        self.batch_size = int(os.getenv("BATCH_SIZE", "100"))
        self.max_attempts = int(os.getenv("HTTP_MAX_ATTEMPTS", "4"))
        if not 1 <= self.batch_size <= 100:
            raise ValueError("BATCH_SIZE must be between 1 and 100")
        if not 1 <= self.max_attempts <= 10:
            raise ValueError("HTTP_MAX_ATTEMPTS must be between 1 and 10")

    def validate_credentials(self):
        if not self.username or not self.password:
            raise ValueError(
                "Set PIN_API_USERNAME and PIN_API_PASSWORD for an active admin account"
            )
