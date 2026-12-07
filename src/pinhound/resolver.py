"""Build the dependency graph of a workflow by walking it breadth first."""

from collections import deque
from typing import Literal

from pinhound.github.api import GitHub
from pinhound.model import Edge, Graph, Node, Ref
from pinhound.parser.action import parse_action
from pinhound.parser.workflow import parse_workflow
from pinhound.parser.yamlfile import Found


def node_id(owner: str, repo: str, sha: str, path: str) -> str:
    return f"{owner.lower()}/{repo.lower()}@{sha}:{path}"


def resolve(gh: GitHub, owner: str, repo: str, path: str, ref: str) -> Graph:
    """Follow every remote `uses:` from the workflow at owner/repo/path@ref."""
    sha = gh.resolve_ref(owner, repo, ref)
    root_id = node_id(owner, repo, sha, path)
    root = Node(id=root_id, kind="workflow", repo=f"{owner}/{repo}".lower(), sha=sha, path=path)
    text = gh.get_file(owner, repo, sha, path)

    nodes = {root.id: root}
    edges: list[Edge] = []
    queue = deque([(root, parse_workflow(text, file=root.id))])
    while queue:
        node, found = queue.popleft()
        for uses in found.refs:
            # Local paths and docker images are handled in a later step.
            if uses.kind not in ("action", "reusable"):
                continue
            child, child_found = _fetch(gh, uses)
            edges.append(
                Edge(
                    src=node.id,
                    dst=child.id,
                    ref=uses,
                    boundary=child.repo != node.repo,
                    resolved_sha=child.sha,
                )
            )
            # Two moving refs can point at each other, so a node is expanded only once.
            if child.id not in nodes:
                nodes[child.id] = child
                queue.append((child, child_found))

    # Sorted so two runs on the same commits give the same output.
    return Graph(
        nodes=sorted(nodes.values(), key=lambda n: n.id),
        edges=sorted(edges, key=lambda e: (e.src, e.ref.line, e.dst)),
    )


def _fetch(gh: GitHub, uses: Ref) -> tuple[Node, Found]:
    owner, repo = uses.owner, uses.repo
    if owner is None or repo is None or uses.ref is None:
        raise ValueError(f"not a remote uses: {uses.raw}")
    sha = gh.resolve_ref(owner, repo, uses.ref)

    kind: Literal["reusable", "composite", "docker", "node"]
    found: Found
    if uses.kind == "reusable":
        path = uses.path or ""
        found = parse_workflow(
            gh.get_file(owner, repo, sha, path), file=node_id(owner, repo, sha, path)
        )
        kind = "reusable"
    else:
        path, text = gh.get_action(owner, repo, sha, uses.path)
        action = parse_action(text, file=node_id(owner, repo, sha, path))
        found = action
        if action.using == "composite":
            kind = "composite"
        elif action.using == "docker":
            kind = "docker"
        else:
            kind = "node"

    node = Node(
        id=node_id(owner, repo, sha, path),
        kind=kind,
        repo=f"{owner}/{repo}".lower(),
        sha=sha,
        path=path,
    )
    return node, found
