"""Ref and file lookups on top of the client and the cache."""

import base64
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
            raise Inaccessible(f"GET {url}: {resp.status_code}")
        if resp.status_code != 200:
            raise ApiError(f"GET {url}: {resp.status_code}", status=resp.status_code)
        return resp.json()
