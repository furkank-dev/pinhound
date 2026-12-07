"""Ref and file lookups on top of the client and the cache."""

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
