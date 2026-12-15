"""Data model shared by the parser, resolver and report."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

SCHEMA_VERSION = "1"

RefKind = Literal[
    "action",
    "reusable",
    "local_action",
    "local_reusable",
    "self_action",
    "self_reusable",
    "docker_uses",
]
RefType = Literal["sha40", "short_sha", "symbolic", "none"]
ImageSource = Literal["job_container", "service", "docker_uses", "action_image", "dockerfile_from"]
Verdict = Literal["safe", "exposed", "unknown"]
# What the lock that should cover a moving ref says about it.
LockCoverage = Literal["covered", "not_covered", "no_lock", "unreadable"]


class _Model(BaseModel):
    # Fail on a misspelled field name instead of quietly keeping it.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Ref(_Model):
    raw: str
    kind: RefKind
    owner: str | None = None
    repo: str | None = None
    path: str | None = None
    ref: str | None = None
    ref_type: RefType = "none"
    file: str
    line: int


class ImageRef(_Model):
    raw: str
    registry: str | None = None
    name: str
    tag: str | None = None
    digest: str | None = None
    source: ImageSource
    dynamic: bool = False
    file: str
    line: int


# "action" is an action whose action.yml could not be read, so its type is unknown.
NodeKind = Literal["workflow", "reusable", "composite", "node", "docker", "action", "image"]
NodeStatus = Literal["ok", "inaccessible", "api_error", "parse_error", "limit"]


class Node(_Model):
    id: str
    kind: NodeKind
    repo: str | None = None
    sha: str | None = None
    path: str | None = None
    lock: Literal["present", "absent", "unreadable", "n/a"] = "n/a"
    status: NodeStatus = "ok"
    # Why the node is not "ok", in words a user can act on.
    error: str | None = None


class Edge(_Model):
    src: str
    dst: str
    # Exactly one of these: a `uses:` value or a container image.
    ref: Ref | None = None
    image: ImageRef | None = None
    boundary: bool
    # Where the ref points today.
    resolved_sha: str | None = None
    lock_owner: str | None = None
    # Set only for a moving ref, when locks are read.
    coverage: LockCoverage | None = None
    # The commit the lock pins; the walk goes on from here, as the runner does.
    locked_sha: str | None = None
    # The edge leads back to a node on its own path from the root.
    cycle: bool = False

    @model_validator(mode="after")
    def _one_target(self) -> "Edge":
        if (self.ref is None) == (self.image is None):
            raise ValueError("an edge needs either ref or image")
        return self

    @property
    def raw(self) -> str:
        """The value as written in the file."""
        return self._target().raw

    @property
    def line(self) -> int:
        return self._target().line

    def _target(self) -> Ref | ImageRef:
        if self.ref is not None:
            return self.ref
        if self.image is not None:
            return self.image
        raise ValueError("edge without ref or image")


class Graph(_Model):
    nodes: list[Node] = []
    edges: list[Edge] = []


class Finding(_Model):
    target: str
    verdict: Verdict
    codes: list[str]
    message: str
    evidence: list[str]


class ChainVerdict(_Model):
    path: list[str]
    verdict: Verdict
    weakest: str


class Report(_Model):
    schema_version: str = SCHEMA_VERSION
    tool_version: str
    generated_at: str
    target: str
    settings: dict[str, Any] = {}
    graph: Graph = Graph()
    findings: list[Finding] = []
    chains: list[ChainVerdict] = []
    summary: dict[str, Any] = {}


def report_schema() -> str:
    # Sorted keys keep the committed schema file stable between runs.
    return json.dumps(Report.model_json_schema(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    print(report_schema(), end="")
