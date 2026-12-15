"""Read a GitHub Actions lockfile (.github/workflows/actions.lock).

This is the only module that knows the file format, so a format change touches
one place. The format is described in docs/lockfile-format.md and was checked
against the JSON schemas in github/actions-lockfile.
"""

import re
from dataclasses import dataclass
from typing import Any

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from pinhound.parser.errors import ParseError
from pinhound.parser.yamlfile import line_of, load

PATH = ".github/workflows/actions.lock"

# v0.0.1 keyed dependencies another way. v0.0.2 and v0.0.3 differ only in `hostname`.
VERSIONS = ("v0.0.2", "v0.0.3")
TOP_FIELDS = {"version", "workflows", "dependencies"}
ENTRY_FIELDS = {"ref", "commit", "owner_id", "repo_id", "hostname", "uses"}
REQUIRED = {"ref", "commit", "owner_id", "repo_id"}

# The schema's pin pattern: owner/repo@ref, no sub-action path.
PIN = re.compile(r"([^/@:]+)/([^/@:]+)@([^:]+)")
COMMIT = re.compile(r"sha1-([0-9a-fA-F]{40})")


def pin_key(owner: str, repo: str, ref: str) -> str:
    # As in the runner: owner and repo ignore case, a git ref does not.
    return f"{owner.lower()}/{repo.lower()}@{ref}"


@dataclass(frozen=True)
class Locked:
    """One dependency entry: what owner/repo@ref is locked to."""

    key: str
    ref: str
    sha: str
    # Direct dependencies of a composite action, as pin keys.
    uses: tuple[str, ...] = ()


@dataclass(frozen=True)
class Lock:
    version: str
    # Workflow path -> pin keys it depends on.
    workflows: dict[str, tuple[str, ...]]
    dependencies: dict[str, Locked]

    def get(self, owner: str, repo: str, ref: str) -> Locked | None:
        """The entry for an action at a ref, keyed as written in `uses:`.

        A sub-action path is not part of the key: the runner downloads
        owner/repo@ref once and takes every path from that tree.
        """
        return self.dependencies.get(pin_key(owner, repo, ref))


def parse_lock(text: str, *, file: str) -> Lock:
    """Parse a lockfile, or raise ParseError for anything this reader does not know.

    A lock that is only partly understood is not used at all: guessing could
    call a moving ref locked when it is not.
    """
    doc = load(text, file=file)
    if not isinstance(doc, CommentedMap):
        raise ParseError("a lockfile must be a mapping", file=file)
    _no_other_keys(doc, TOP_FIELDS, file=file, what="lockfile")

    version = doc.get("version")
    if version not in VERSIONS:
        raise ParseError(
            f"lockfile version {version!r} is not supported ({', '.join(VERSIONS)})",
            file=file,
            line=line_of(doc, "version") if "version" in doc else None,
        )

    workflows = {}
    for path, pins in _mapping(doc, "workflows", file=file).items():
        if not isinstance(pins, CommentedSeq):
            raise ParseError(f"workflow {path!r} must list pins", file=file)
        workflows[str(path)] = tuple(_pin(p, file=file) for p in pins)

    deps: dict[str, Locked] = {}
    entries = _mapping(doc, "dependencies", file=file)
    for key, entry in entries.items():
        line = line_of(entries, key)
        pin = _pin(key, file=file, line=line)
        if not isinstance(entry, CommentedMap):
            raise ParseError(f"dependency {key!r} must be a mapping", file=file, line=line)
        _no_other_keys(entry, ENTRY_FIELDS, file=file, what=f"dependency {key!r}")
        missing = REQUIRED - set(entry)
        if missing:
            raise ParseError(
                f"dependency {key!r} has no {', '.join(sorted(missing))}", file=file, line=line
            )
        commit = COMMIT.fullmatch(str(entry["commit"]))
        if commit is None:
            raise ParseError(
                f"dependency {key!r}: commit must be sha1-<40 hex>, got {entry['commit']!r}",
                file=file,
                line=line,
            )
        # Only github.com is scanned, so an entry for another host can never match.
        if entry.get("hostname", "github.com") != "github.com":
            continue
        if pin in deps:
            raise ParseError(f"dependency {key!r} is listed twice", file=file, line=line)
        uses = entry.get("uses", CommentedSeq())
        if not isinstance(uses, CommentedSeq):
            raise ParseError(f"dependency {key!r}: uses must be a list", file=file, line=line)
        deps[pin] = Locked(
            key=pin,
            ref=str(entry["ref"]),
            sha=commit.group(1).lower(),
            uses=tuple(_pin(u, file=file, line=line) for u in uses),
        )

    return Lock(version=version, workflows=workflows, dependencies=deps)


def _pin(value: Any, *, file: str, line: int | None = None) -> str:
    match = PIN.fullmatch(str(value))
    if match is None:
        raise ParseError(f"{value!r} is not owner/repo@ref", file=file, line=line)
    return pin_key(*match.groups())


def _mapping(doc: CommentedMap, key: str, *, file: str) -> CommentedMap:
    # Both sections may be left out, or written as an empty `key:`.
    value = doc.get(key)
    if value is None:
        return CommentedMap()
    if not isinstance(value, CommentedMap):
        raise ParseError(f"{key} must be a mapping", file=file, line=line_of(doc, key))
    return value


def _no_other_keys(mapping: CommentedMap, known: set[str], *, file: str, what: str) -> None:
    unknown = sorted(str(k) for k in mapping if k not in known)
    if unknown:
        raise ParseError(
            f"{what} has unknown field {unknown[0]!r}", file=file, line=line_of(mapping, unknown[0])
        )
