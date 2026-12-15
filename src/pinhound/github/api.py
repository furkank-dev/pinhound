"""Ref and file lookups on top of the client and the cache."""

import base64
import json
from typing import Any
from urllib.parse import quote

from pinhound.github.cache import Cache
from pinhound.github.client import ApiError, Client
from pinhound.parser.uses import SHA40

# 403 and 451 are here too: a private or blocked repo is as unreadable as a missing one.
INACCESSIBLE = {403, 404, 422, 451}


class Inaccessible(Exception):
    """The repo, commit or file does not exist or cannot be read."""

    code = "B1"

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class GitHub:
    def __init__(self, client: Client, cache: Cache) -> None:
        self.client = client
        self.cache = cache

    def resolve_ref(self, owner: str, repo: str, ref: str) -> str:
        """Return the full commit SHA that a branch, tag or short SHA points to now."""
        if SHA40.fullmatch(ref):
            return ref.lower()
        # A branch name can hold a slash, which would split the URL path.
        path = f"/repos/{owner}/{repo}/commits/{quote(ref, safe='')}"
        cached = self.cache.get_sha(owner, repo, ref)
        if cached:
            self.client.log.cached(path)
            return cached

        # This media type returns only the SHA, not the commit with its author.
        resp = self.client.get(path, accept="application/vnd.github.sha")
        if resp.status_code in INACCESSIBLE:
            raise Inaccessible(f"{owner}/{repo}@{ref}: {resp.status_code}")
        sha = resp.text.strip()
        if resp.status_code != 200 or not SHA40.fullmatch(sha):
            raise ApiError(f"GET {path}: {resp.status_code}", status=resp.status_code)
        self.cache.put_sha(owner, repo, ref, sha)
        return sha

    def get_file(self, owner: str, repo: str, sha: str, path: str) -> str:
        """Return the text of a file at a commit."""
        url = f"/repos/{owner}/{repo}/contents/{quote(path)}?ref={sha}"
        cached = self.cache.get_file(owner, repo, sha, path)
        if cached is not None:
            self.client.log.cached(url)
            return cached.decode()

        data = self._json(url)
        if not isinstance(data, dict) or data.get("type") != "file":
            raise Inaccessible(f"{owner}/{repo}@{sha}:{path}: not a file")
        # Over 1 MB the contents API leaves out the content, the blobs API still has it.
        if data.get("encoding") != "base64":
            data = self._json(f"/repos/{owner}/{repo}/git/blobs/{data['sha']}")
        content = base64.b64decode(data["content"])
        self.cache.put_file(owner, repo, sha, path, content)
        return content.decode()

    def get_optional_file(self, owner: str, repo: str, sha: str, path: str) -> str | None:
        """Like get_file, but None when the commit has no such file.

        Only for a commit already read: then a 404 means the file is not there,
        which cannot change, so the answer is cached too.
        """
        if self.cache.is_missing(owner, repo, sha, path):
            self.client.log.cached(f"/repos/{owner}/{repo}/contents/{quote(path)}?ref={sha}")
            return None
        try:
            return self.get_file(owner, repo, sha, path)
        except Inaccessible as e:
            if e.status != 404:
                raise
            self.cache.put_missing(owner, repo, sha, path)
            return None

    def get_action(self, owner: str, repo: str, sha: str, directory: str | None) -> tuple[str, str]:
        """Return the path and text of the action.yml (or action.yaml) in a directory."""
        prefix = f"{directory.strip('/')}/" if directory else ""
        try:
            path = prefix + "action.yml"
            return path, self.get_file(owner, repo, sha, path)
        except Inaccessible:
            path = prefix + "action.yaml"
            return path, self.get_file(owner, repo, sha, path)

    def _json(self, url: str) -> Any:
        resp = self.client.get(url)
        if resp.status_code in INACCESSIBLE:
            raise Inaccessible(f"GET {url}: {resp.status_code}", status=resp.status_code)
        if resp.status_code != 200:
            raise ApiError(f"GET {url}: {resp.status_code}", status=resp.status_code)
        return resp.json()

    def list_workflows(self, owner: str, repo: str, sha: str) -> list[str]:
        """Return the paths of the workflow files in .github/workflows at a commit."""
        folder = ".github/workflows"
        url = f"/repos/{owner}/{repo}/contents/{folder}?ref={sha}"
        # The trailing slash keeps the listing apart from a file with the same path.
        cached = self.cache.get_file(owner, repo, sha, folder + "/")
        if cached is not None:
            self.client.log.cached(url)
            return json.loads(cached)  # type: ignore[no-any-return]

        try:
            entries = self._json(url)
        except Inaccessible:
            entries = []
        if not isinstance(entries, list):
            raise Inaccessible(f"{owner}/{repo}@{sha}:{folder}: not a folder")
        paths = sorted(
            e["path"]
            for e in entries
            if e.get("type") == "file" and e["name"].endswith((".yml", ".yaml"))
        )
        self.cache.put_file(owner, repo, sha, folder + "/", json.dumps(paths).encode())
        return paths
