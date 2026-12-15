"""SQLite cache for file contents and ref lookups."""

import os
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

REF_TTL = 3600

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    owner TEXT, repo TEXT, sha TEXT, path TEXT, content BLOB,
    PRIMARY KEY (owner, repo, sha, path)
);
CREATE TABLE IF NOT EXISTS missing (
    owner TEXT, repo TEXT, sha TEXT, path TEXT,
    PRIMARY KEY (owner, repo, sha, path)
);
CREATE TABLE IF NOT EXISTS refs (
    owner TEXT, repo TEXT, ref TEXT, sha TEXT, fetched_at REAL,
    PRIMARY KEY (owner, repo, ref)
);
"""


def default_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "pinhound" / "cache.sqlite"


class Cache:
    def __init__(
        self,
        path: Path | str = ":memory:",
        *,
        ttl: float = REF_TTL,
        now: Callable[[], float] = time.time,
    ) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.executescript(SCHEMA)
        self._ttl = ttl
        self._now = now

    # GitHub ignores case in owner and repo names, refs and paths keep theirs.
    def get_file(self, owner: str, repo: str, sha: str, path: str) -> bytes | None:
        row = self._db.execute(
            "SELECT content FROM files WHERE owner=? AND repo=? AND sha=? AND path=?",
            (owner.lower(), repo.lower(), sha, path),
        ).fetchone()
        return row[0] if row else None

    def put_file(self, owner: str, repo: str, sha: str, path: str, content: bytes) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?)",
                (owner.lower(), repo.lower(), sha, path, content),
            )

    def is_missing(self, owner: str, repo: str, sha: str, path: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM missing WHERE owner=? AND repo=? AND sha=? AND path=?",
            (owner.lower(), repo.lower(), sha, path),
        ).fetchone()
        return row is not None

    def put_missing(self, owner: str, repo: str, sha: str, path: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO missing VALUES (?, ?, ?, ?)",
                (owner.lower(), repo.lower(), sha, path),
            )

    def get_sha(self, owner: str, repo: str, ref: str) -> str | None:
        # A file at a sha never changes, but a branch or tag can move.
        row = self._db.execute(
            "SELECT sha FROM refs WHERE owner=? AND repo=? AND ref=? AND fetched_at>?",
            (owner.lower(), repo.lower(), ref, self._now() - self._ttl),
        ).fetchone()
        return row[0] if row else None

    def put_sha(self, owner: str, repo: str, ref: str, sha: str) -> None:
        with self._db:
            self._db.execute(
                "INSERT OR REPLACE INTO refs VALUES (?, ?, ?, ?, ?)",
                (owner.lower(), repo.lower(), ref, sha, self._now()),
            )

    def stats(self) -> dict[str, int]:
        files = self._db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        refs = self._db.execute("SELECT COUNT(*) FROM refs").fetchone()[0]
        return {"files": files, "refs": refs}

    def clear(self) -> None:
        with self._db:
            self._db.execute("DELETE FROM files")
            self._db.execute("DELETE FROM missing")
            self._db.execute("DELETE FROM refs")

    def close(self) -> None:
        self._db.close()
