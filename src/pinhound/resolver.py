"""Build the dependency graph of a workflow by walking it breadth first."""

from collections import Counter, defaultdict, deque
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


@dataclass(frozen=True)
class Limits:
    # The runner stops nesting composite actions at 10, so a deeper chain cannot run anyway.
    max_depth: int = 10
    # Files read from one repo, so one repo with many paths cannot use up the rate limit.
    repo_budget: int = 50


def resolve(
    gh: GitHub, owner: str, repo: str, path: str, ref: str, limits: Limits = Limits()
) -> Graph:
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
    return _Walk(gh, limits).run(root, found)


@dataclass
class _Open:
    """A node whose `uses:` are still to be followed."""

    node: Node
    found: Found
    depth: int


class _Walk:
    def __init__(self, gh: GitHub, limits: Limits) -> None:
        self.gh = gh
        self.limits = limits
        self.nodes: dict[str, Node] = {}
        self.edges: list[Edge] = []
        # The same `uses:` in many files is read once.
        self.fetched: dict[tuple[str, ...], tuple[Node, Found | None]] = {}
        self.per_repo: Counter[str] = Counter()

    def run(self, root: Node, found: Found) -> Graph:
        self.nodes[root.id] = root
        queue = deque([_Open(root, found, depth=0)])
        while queue:
            parent = queue.popleft()
            for uses in parent.found.refs:
                # Local paths and docker images are handled in a later step.
                if uses.kind not in ("action", "reusable"):
                    continue
                child, child_found = self._visit(uses, depth=parent.depth + 1)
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
                        queue.append(_Open(child, child_found, parent.depth + 1))

        # Sorted so two runs on the same commits give the same output.
        edges = sorted(self.edges, key=lambda e: (e.src, e.ref.line, e.dst))
        return Graph(
            nodes=sorted(self.nodes.values(), key=lambda n: n.id),
            edges=mark_cycles(root.id, edges),
        )

    def _visit(self, uses: Ref, depth: int) -> tuple[Node, Found | None]:
        owner, repo, ref = uses.owner, uses.repo, uses.ref
        if owner is None or repo is None or ref is None:
            raise ValueError(f"not a remote uses: {uses.raw}")
        key = (_repo(owner, repo), uses.kind, uses.path or "", ref)
        if key in self.fetched:
            return self.fetched[key]

        reason = None
        if depth > self.limits.max_depth:
            reason = f"deeper than the depth limit ({self.limits.max_depth})"
        elif self.per_repo[key[0]] >= self.limits.repo_budget:
            reason = f"more than {self.limits.repo_budget} files read from {key[0]}"
        if reason:
            # Not stored in self.fetched: the same ref may be reached again from a shorter path.
            kind, path = _before_reading(uses)
            return self._failed(owner, repo, ref, None, path, kind, "limit", reason), None

        self.per_repo[key[0]] += 1
        self.fetched[key] = self._fetch(uses, owner, repo, ref)
        return self.fetched[key]

    def _fetch(self, uses: Ref, owner: str, repo: str, ref: str) -> tuple[Node, Found | None]:
        reusable = uses.kind == "reusable"
        kind, path = _before_reading(uses)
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
        error: Exception | str,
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


def mark_cycles(root: str, edges: list[Edge]) -> list[Edge]:
    """Set `cycle` on every edge that leads back to a node on its own path."""
    children: dict[str, list[int]] = defaultdict(list)
    for i, edge in enumerate(edges):
        children[edge.src].append(i)

    back: set[int] = set()
    on_path: set[str] = set()
    done: set[str] = set()
    # Depth first with an explicit stack: on_path is exactly the nodes on the stack.
    stack = [(root, iter(children[root]))]
    on_path.add(root)
    while stack:
        node, rest = stack[-1]
        step = next(rest, None)
        if step is None:
            stack.pop()
            on_path.discard(node)
            done.add(node)
            continue
        dst = edges[step].dst
        if dst in on_path:
            back.add(step)
        elif dst not in done:
            on_path.add(dst)
            stack.append((dst, iter(children[dst])))

    return [e.model_copy(update={"cycle": True}) if i in back else e for i, e in enumerate(edges)]


def _repo(owner: str, repo: str) -> str:
    return f"{owner}/{repo}".lower()


def _before_reading(uses: Ref) -> tuple[NodeKind, str]:
    """Kind and path of the node a `uses:` points to, before its file is read."""
    if uses.kind == "reusable":
        return "reusable", uses.path or ""
    # The real file may be action.yaml; this name is kept only if it is never read.
    directory = (uses.path or "").strip("/")
    return "action", f"{directory}/action.yml" if directory else "action.yml"


def _action_kind(using: str) -> NodeKind:
    if using == "composite":
        return "composite"
    if using == "docker":
        return "docker"
    return "node"
