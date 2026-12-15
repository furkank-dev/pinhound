"""Does the lock that should cover a dependency actually cover it?

Which lock that is (the lock owner) comes from the resolver. This module reads
that repo's actions.lock at that commit and looks the dependency up.
"""

from dataclasses import dataclass
from typing import Literal

from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.client import ApiError
from pinhound.lockfile.reader import PATH, Lock, parse_lock
from pinhound.model import LockCoverage, Ref
from pinhound.parser.errors import ParseError

LockState = Literal["present", "absent", "unreadable"]


@dataclass(frozen=True)
class LockRead:
    state: LockState
    lock: Lock | None = None
    error: str | None = None


@dataclass(frozen=True)
class Check:
    coverage: LockCoverage
    # The commit the lock pins, when covered.
    sha: str | None = None
    # Why the lock could not be used, when unreadable.
    error: str | None = None


class Locks:
    """Reads each repo@sha's lock once and answers coverage questions."""

    def __init__(self, gh: GitHub) -> None:
        self.gh = gh
        self.read: dict[str, LockRead] = {}

    def at(self, owner: str) -> LockRead:
        """The lock of `owner`, written owner/repo@sha."""
        if owner not in self.read:
            self.read[owner] = self._read(owner)
        return self.read[owner]

    def check(self, owner: str, uses: Ref) -> Check:
        """Is this `uses:` covered by the lock of `owner`?"""
        read = self.at(owner)
        if read.state == "absent":
            return Check("no_lock")
        if read.lock is None:
            return Check("unreadable", error=read.error)
        # A reusable workflow call is never written into a lock.
        if uses.kind != "action" or uses.owner is None or uses.repo is None or uses.ref is None:
            return Check("not_covered")
        entry = read.lock.get(uses.owner, uses.repo, uses.ref)
        if entry is None:
            return Check("not_covered")
        return Check("covered", sha=entry.sha)

    def _read(self, owner: str) -> LockRead:
        repo, _, sha = owner.partition("@")
        org, _, name = repo.partition("/")
        try:
            text = self.gh.get_optional_file(org, name, sha, PATH)
        except (Inaccessible, ApiError) as e:
            return LockRead("unreadable", error=str(e))
        if text is None:
            return LockRead("absent")
        try:
            return LockRead("present", parse_lock(text, file=f"{owner}:{PATH}"))
        except ParseError as e:
            return LockRead("unreadable", error=str(e))
