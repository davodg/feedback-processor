import base64
import json
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from uuid import UUID, uuid4

import httpx

from config import Config


class ApiError(RuntimeError):
    def __init__(self, message, *, status=None, key=None, invalid_items=()):
        super().__init__(message)
        self.status = status
        self.key = key
        self.invalid_items = invalid_items


class PinApi:
    retry_statuses = {429, 500, 502, 503, 504}

    def __init__(self, config=None, *, client=None, sleep=time.sleep, clock=time.monotonic):
        self.config = config or Config()
        self.config.validate_credentials()
        self.client = client or httpx.Client(
            base_url=self.config.pin_api_url,
            timeout=httpx.Timeout(30, connect=5),
            headers={"User-Agent": self.config.processor_user_agent},
            follow_redirects=False,
        )
        self._owns_client = client is None
        self.sleep, self.clock = sleep, clock
        self._identity = None
        self.token = None
        self.token_expires = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self._owns_client:
            self.client.close()

    def _login(self):
        response = self._request(
            "/auth/token", {"username": self.config.username, "password": self.config.password}
        )
        try:
            data = response.json()
            token, expires = data["access_token"], data["expires_in"]
            if (
                not isinstance(token, str)
                or not token
                or type(expires) is not int
                or expires <= 0
                or data["token_type"].lower() != "bearer"
            ):
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError("Invalid authentication response") from None
        if self._identity is not None and self._subject(token) != self._identity:
            raise ApiError("Authenticated user ID changed; refusing unsafe replay")
        self.token = token
        self.token_expires = self.clock() + max(0, expires - 30)

    @staticmethod
    def _subject(token):
        # Identity binding only, not signature verification or authorization.
        # Token is obtained from the configured API; the API validates every request.
        try:
            segment = token.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
            return str(UUID(claims["sub"]))
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            raise ApiError("Authentication response has no valid user identity") from None

    def identity(self):
        if not self.token or self.clock() >= self.token_expires:
            self._login()
        self._identity = self._subject(self.token)
        return self._identity

    def _delay(self, response, attempt):
        if response is not None and response.headers.get("Retry-After"):
            value = response.headers["Retry-After"]
            try:
                return max(0, int(value))
            except ValueError:
                try:
                    return max(
                        0,
                        (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds(),
                    )
                except (ValueError, TypeError, OverflowError):
                    pass
        return random.uniform(0, min(8, 2**attempt))

    def _request(self, path, payload, key=None, not_after=None):
        content = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if key and (not self.token or self.clock() >= self.token_expires):
            self._login()
        deadline = self.clock() + 90
        renewed = False
        response = None
        for attempt in range(self.config.max_attempts):
            remaining = deadline - self.clock()
            if remaining <= 0:
                break
            if not_after is not None and time.time() >= not_after:
                raise ApiError("Safe replay window expired; reconciliation required", key=key)
            headers = {"Content-Type": "application/json"}
            if key:
                headers.update({"Authorization": f"Bearer {self.token}", "Idempotency-Key": key})
            response = None
            try:
                response = self.client.post(
                    path,
                    content=content,
                    headers=headers,
                    timeout=httpx.Timeout(min(30, remaining), connect=min(5, remaining)),
                )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
                pass  # A write may have committed; retries retain exactly the same body and key.
            else:
                if response.status_code == 200:
                    return response
                if (
                    response.status_code == 401
                    and key
                    and not renewed
                    and attempt + 1 < self.config.max_attempts
                ):
                    renewed = True
                    self._login()
                    continue
                if response.status_code not in self.retry_statuses:
                    invalid = []
                    if response.status_code == 422:
                        try:
                            for error in response.json().get("detail", []):
                                loc = error.get("loc", [])
                                if (
                                    len(loc) > 2
                                    and loc[:2] == ["body", "items"]
                                    and type(loc[2]) is int
                                ):
                                    invalid.append(loc[2])
                        except (ValueError, TypeError, AttributeError):
                            pass
                    raise ApiError(
                        f"API rejected request (HTTP {response.status_code})",
                        status=response.status_code,
                        key=key,
                        invalid_items=tuple(invalid),
                    )
            if attempt + 1 >= self.config.max_attempts:
                break
            delay = self._delay(response, attempt)
            if delay >= deadline - self.clock():
                break  # Never retry earlier than Retry-After to fit the budget.
            self.sleep(delay)
        raise ApiError(
            "Retry budget exhausted; batch outcome may be unknown",
            key=key,
            status=response.status_code if response is not None else None,
        )

    def send_batch(self, items, *, key=None, not_after=None):
        key = key or str(uuid4())
        response = self._request(
            "/api/v1/feedback/batch", {"items": items}, key=key, not_after=not_after
        )
        try:
            body = response.json()
        except ValueError:
            raise ApiError("Invalid batch response; outcome may be unknown", key=key) from None
        validate_batch_response(body, len(items), key=key)
        return body


def validate_batch_response(body, count, *, key=None):
    try:
        if (
            type(body["meta"]["created"]) is not int
            or body["meta"]["created"] != count
            or len(body["data"]) != count
        ):
            raise ValueError()
        ids = []
        for index, item in enumerate(body["data"]):
            if type(item["index"]) is not int or item["index"] != index:
                raise ValueError()
            ids.append(str(UUID(item["id"])))
        if len(set(ids)) != len(ids):
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ApiError("Invalid batch response; outcome may be unknown", key=key) from None
