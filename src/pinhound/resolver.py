"""Build the dependency graph of a workflow by walking it breadth first."""

from collections import deque
from dataclasses import dataclass

from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.client import ApiError
from pinhound.model import Edge, Graph, Node, NodeKind, NodeStatus, Ref
from pinhound.parser.action import parse_action
from pinhound.parser.errors import ParseError
from pinhound.parser.workflow import parse_workflow
from pinhound.parser.yamlfile import Found


def node_id(owner: str, repo: str, sha: str, path: str) -> str:
    return f"{owner.lower()}/{repo.lower()}@{sha}:{path}"


def resolve(gh: GitHub, owner: str, repo: str, path: str, ref: str) -> Graph:
    """Follow every remote `uses:` from the workflow at owner/repo/path@ref.

    A problem with the root workflow is raised. Further down it only marks the
    node that failed, so one missing repo does not hide the rest of the graph.
    """
    sha = gh.resolve_ref(owner, repo, ref)
    root = Node(
        id=node_id(owner, repo, sha, path),
        kind="workflow",
        repo=_repo(owner, repo),
        sha=sha,
        path=path,
    )
    found = parse_workflow(gh.get_file(owner, repo, sha, path), file=root.id)
    return _Walk(gh).run(root, found)


@dataclass
class _Open:
    """A node whose `uses:` are still to be followed."""

    node: Node
    found: Found


class _Walk:
    def __init__(self, gh: GitHub) -> None:
        self.gh = gh
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []

    def run(self, root: Node, found: Found) -> Graph:
        self.nodes[root.id] = root
        queue = deque([_Open(root, found)])
        while queue:
            parent = queue.popleft()
            for uses in parent.found.refs:
                # Local paths and docker images are handled in a later step.
                if uses.kind not in ("action", "reusable"):
                    continue
                child, child_found = self._fetch(uses)
                self.edges.append(
                    Edge(
                        src=parent.node.id,
                        dst=child.id,
                        ref=uses,
                        boundary=child.repo != parent.node.repo,
                        resolved_sha=child.sha,
                    )
                )
                # Two moving refs can point at each other, so a node is expanded only once.
                if child.id not in self.nodes:
                    self.nodes[child.id] = child
                    if child_found is not None:
                        queue.append(_Open(child, child_found))

        # Sorted so two runs on the same commits give the same output.
        return Graph(
            nodes=sorted(self.nodes.values(), key=lambda n: n.id),
            edges=sorted(self.edges, key=lambda e: (e.src, e.ref.line, e.dst)),
        )

    def _fetch(self, uses: Ref) -> tuple[Node, Found | None]:
        owner, repo, ref = uses.owner, uses.repo, uses.ref
        if owner is None or repo is None or ref is None:
            raise ValueError(f"not a remote uses: {uses.raw}")
        reusable = uses.kind == "reusable"
        kind: NodeKind = "reusable" if reusable else "action"
        path = (uses.path or "") if reusable else _action_file(uses.path)
        sha: str | None = None

        try:
            sha = self.gh.resolve_ref(owner, repo, ref)
            if reusable:
                found: Found = parse_workflow(
                    self.gh.get_file(owner, repo, sha, path), file=node_id(owner, repo, sha, path)
                )
            else:
                path, text = self.gh.get_action(owner, repo, sha, uses.path)
                action = parse_action(text, file=node_id(owner, repo, sha, path))
                found, kind = action, _action_kind(action.using)
        except Inaccessible as e:
            return self._failed(owner, repo, ref, sha, path, kind, "inaccessible", e), None
        except ApiError as e:
            return self._failed(owner, repo, ref, sha, path, kind, "api_error", e), None
        except ParseError as e:
            return self._failed(owner, repo, ref, sha, path, kind, "parse_error", e), None

        node = Node(
            id=node_id(owner, repo, sha, path),
            kind=kind,
            repo=_repo(owner, repo),
            sha=sha,
            path=path,
        )
        return node, found

    @staticmethod
    def _failed(
        owner: str,
        repo: str,
        ref: str,
        sha: str | None,
        path: str,
        kind: NodeKind,
        status: NodeStatus,
        error: Exception,
    ) -> Node:
        # Without a SHA the ref stands in, so the failed node still has a stable id.
        return Node(
            id=node_id(owner, repo, sha or ref, path),
            kind=kind,
            repo=_repo(owner, repo),
            sha=sha,
            path=path,
            status=status,
            error=str(error),
        )


def _repo(owner: str, repo: str) -> str:
    return f"{owner}/{repo}".lower()


def _action_file(directory: str | None) -> str:
    # Only used to name a node when the real file (action.yml or .yaml) was never read.
    return f"{directory.strip('/')}/action.yml" if directory else "action.yml"


def _action_kind(using: str) -> NodeKind:
    if using == "composite":
        return "composite"
    if using == "docker":
        return "docker"
    return "node"
