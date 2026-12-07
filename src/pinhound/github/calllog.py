"""One line per API call, so a run can show it only ever sent GET."""

import time
from collections.abc import Callable
from pathlib import Path


class CallLog:
    def __init__(self, path: Path | None = None, *, now: Callable[[], float] = time.time) -> None:
        self.path = path
        self._now = now
        self.lines: list[str] = []

    def write(self, method: str, path: str, status: int | str, remaining: str | None) -> None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self._now()))
        line = f"{stamp} {method} {path} {status} {remaining or '-'}"
        self.lines.append(line)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    def cached(self, path: str) -> None:
        # Not a request, but it shows which data the run used.
        self.write("GET", path, "cache", None)
