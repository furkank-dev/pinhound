"""GitHub REST client that can only send GET requests."""

import os
import time
from collections.abc import Callable
from types import TracebackType
from typing import Self

import httpx

from pinhound.github.calllog import CallLog

API = "https://api.github.com"


class ApiError(Exception):
    """The request failed even after retrying, or the network was down."""

    code = "B2"

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def token_from_env() -> str | None:
    # Public repos need no token, so it stays optional.
    return os.environ.get("GH_TOKEN") or None


def is_rate_limited(resp: httpx.Response) -> bool:
    # A plain 403 means no access and retrying will not help. GitHub marks a
    # rate limit with one of these headers.
    if resp.status_code == 429:
        return True
    return resp.status_code == 403 and (
        "Retry-After" in resp.headers or resp.headers.get("X-RateLimit-Remaining") == "0"
    )


class Client:
    def __init__(
        self,
        token: str | None = None,
        *,
        base_url: str = API,
        tries: int = 3,
        max_wait: float = 300,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
        log: CallLog | None = None,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "pinhound",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._http = httpx.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=30
        )
        self._tries = tries
        self._max_wait = max_wait
        self._sleep = sleep
        self._now = now
        self.log = log or CallLog()
        # url -> (etag, last 200 response). A 304 does not count against the limit.
        self._etags: dict[str, tuple[str, httpx.Response]] = {}

    def get(self, path: str, *, accept: str | None = None) -> httpx.Response:
        headers: dict[str, str] = {}
        if accept:
            headers["Accept"] = accept
        key = f"{accept}|{path}"
        cached = self._etags.get(key)
        if cached:
            headers["If-None-Match"] = cached[0]

        for attempt in range(1, self._tries + 1):
            last = attempt == self._tries
            try:
                resp = self._http.get(path, headers=headers)
            except httpx.TransportError as e:
                self.log.write("GET", path, "error", None)
                if last:
                    raise ApiError(f"GET {path}: {e}") from e
                self._sleep(2 ** (attempt - 1))
                continue

            self.log.write("GET", path, resp.status_code, resp.headers.get("X-RateLimit-Remaining"))
            if resp.status_code == 304 and cached:
                return cached[1]
            if resp.status_code >= 500 or is_rate_limited(resp):
                if last:
                    raise ApiError(
                        f"GET {path}: {resp.status_code} after {self._tries} tries",
                        status=resp.status_code,
                    )
                self._sleep(self._wait(resp, attempt))
                continue

            etag = resp.headers.get("ETag")
            if etag and resp.status_code == 200:
                self._etags[key] = (etag, resp)
            return resp
        raise AssertionError("unreachable")

    def _wait(self, resp: httpx.Response, attempt: int) -> float:
        if "Retry-After" in resp.headers:
            wait = float(resp.headers["Retry-After"])
        elif (
            resp.headers.get("X-RateLimit-Remaining") == "0" and "X-RateLimit-Reset" in resp.headers
        ):
            wait = float(resp.headers["X-RateLimit-Reset"]) - self._now() + 1
        else:
            wait = 2 ** (attempt - 1)
        # The primary limit can reset an hour later. Better to stop than hang.
        if wait > self._max_wait:
            raise ApiError(f"rate limited, reset in {wait:.0f}s", status=resp.status_code)
        return max(wait, 0)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
