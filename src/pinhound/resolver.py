"""Build the dependency graph of a workflow by walking it breadth first."""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, replace

from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.client import ApiError
from pinhound.lockfile.coverage import Check, Locks
from pinhound.model import Edge, Graph, ImageRef, Node, NodeKind, NodeStatus, Ref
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
    gh: GitHub,
    owner: str,
    repo: str,
    path: str,
    ref: str,
    limits: Limits = Limits(),
    *,
    read_locks: bool = True,
) -> Graph:
    """Follow every `uses:` from the workflow at owner/repo/path@ref.

    A problem with the root workflow is raised. Further down it only marks the
    node that failed, so one missing repo does not hide the rest of the graph.
    With read_locks, an action that its lock owner's actions.lock covers is
    followed at the locked commit, which is the one the runner checks out.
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
    return _Walk(gh, limits, root, Locks(gh) if read_locks else None).run(found)


@dataclass(frozen=True)
class _Target:
    """What a `uses:` points to: a workflow file or an action folder at a ref."""

    owner: str
    repo: str
    ref: str
    path: str | None
    reusable: bool
    # A "./x" action: read from the root repo as a stand-in for the job's workspace.
    workspace: bool = False
    # ref is the commit a lock pins, not the one written in `uses:`.
    locked: bool = False


@dataclass
class _Open:
    """A node whose `uses:` are still to be followed."""

    node: Node
    found: Found
    depth: int
    # owner/repo@sha whose actions.lock should cover the actions this file uses.
    lock: str


class _Walk:
    def __init__(self, gh: GitHub, limits: Limits, root: Node, locks: Locks | None) -> None:
        self.gh = gh
        self.limits = limits
        self.root = root
        self.locks = locks
        self.nodes: dict[str, Node] = {root.id: root}
        self.edges: list[Edge] = []
        # The same target used from many files is read once.
        self.fetched: dict[_Target, tuple[Node, Found | None]] = {}
        self.per_repo: Counter[str] = Counter()

    def run(self, found: Found) -> Graph:
        queue = deque([_Open(self.root, found, depth=0, lock=_at(self.root))])
        while queue:
            parent = queue.popleft()
            for uses in parent.found.refs:
                target = self._target(uses, parent.node)
                if target is None:
                    continue
                check = self._check(uses, parent.lock)
                today = None
                if check is not None and check.sha is not None:
                    today = self._today(target)
                    target = replace(target, ref=check.sha, locked=True)
                child, child_found = self._visit(target, depth=parent.depth + 1)
                self.edges.append(
                    Edge(
                        src=parent.node.id,
                        dst=child.id,
                        ref=uses,
                        boundary=child.repo != parent.node.repo,
                        resolved_sha=today if target.locked else child.sha,
                        # Reusable calls never go into a lock, and same-commit refs need none.
                        lock_owner=parent.lock if uses.kind == "action" else None,
                        coverage=check.coverage if check else None,
                        locked_sha=check.sha if check else None,
                    )
                )
                # Two moving refs can point at each other, so a node is expanded only once.
                if child.id in self.nodes:
                    continue
                self.nodes[child.id] = child
                if child_found is not None:
                    # A called workflow is covered by its own repo's lock; an action's
                    # dependencies by the lock of the file that uses the action.
                    lock = _at(child) if target.reusable else parent.lock
                    queue.append(_Open(child, child_found, parent.depth + 1, lock))

            for image in parent.found.images:
                self._add_image(parent.node, image)

        # Sorted so two runs on the same commits give the same output.
        edges = sorted(self.edges, key=lambda e: (e.src, e.line, e.dst))
        return Graph(
            nodes=sorted((self._with_lock(n) for n in self.nodes.values()), key=lambda n: n.id),
            edges=mark_cycles(self.root.id, edges),
        )

    def _check(self, uses: Ref, lock: str) -> Check | None:
        """Ask the lock owner's lock about a moving remote ref."""
        if self.locks is None or uses.kind not in ("action", "reusable"):
            return None
        if uses.ref_type == "sha40":
            return None
        return self.locks.check(lock, uses)

    def _today(self, target: _Target) -> str | None:
        # Only to show how far the lock is behind; a deleted tag does not stop the run.
        try:
            return self.gh.resolve_ref(target.owner, target.repo, target.ref)
        except (Inaccessible, ApiError):
            return None

    def _with_lock(self, node: Node) -> Node:
        # Only workflow files own a lock; an action's lock is the one of the file using it.
        if self.locks is None or node.kind not in ("workflow", "reusable") or node.status != "ok":
            return node
        return node.model_copy(update={"lock": self.locks.at(_at(node)).state})

    def _add_image(self, parent: Node, image: ImageRef) -> None:
        # Images are leaves: what runs inside one is outside what a workflow pins.
        node = Node(id=f"image:{image.raw}", kind="image", path=image.raw)
        self.nodes.setdefault(node.id, node)
        # Image tags are not in actions.lock, so no lock_owner.
        self.edges.append(Edge(src=parent.id, dst=node.id, image=image, boundary=False))

    def _target(self, uses: Ref, parent: Node) -> _Target | None:
        reusable = uses.kind.endswith("reusable")
        if uses.kind in ("action", "reusable"):
            if uses.owner is None or uses.repo is None or uses.ref is None:
                raise ValueError(f"not a remote uses: {uses.raw}")
            return _Target(uses.owner, uses.repo, uses.ref, uses.path, reusable)
        if uses.kind == "local_action":
            # "./x" is read from the job's workspace. actions/checkout puts the commit
            # that triggered the run there by default, which is the root workflow's.
            where = self.root
        elif uses.kind in ("local_reusable", "self_action", "self_reusable"):
            where = parent
        else:
            # docker:// is added as an image from Found.images.
            return None
        owner, _, repo = (where.repo or "").partition("/")
        workspace = uses.kind == "local_action"
        return _Target(owner, repo, where.sha or "", uses.path, reusable, workspace)

    def _visit(self, target: _Target, depth: int) -> tuple[Node, Found | None]:
        if target in self.fetched:
            return self.fetched[target]

        repo = _repo(target.owner, target.repo)
        reason = None
        if depth > self.limits.max_depth:
            reason = f"deeper than the depth limit ({self.limits.max_depth})"
        elif self.per_repo[repo] >= self.limits.repo_budget:
            reason = f"more than {self.limits.repo_budget} files read from {repo}"
        if reason:
            # Not stored in self.fetched: the same target may be reached again from a shorter path.
            return _failed(target, None, _before_reading(target), "limit", reason), None

        self.per_repo[repo] += 1
        self.fetched[target] = self._fetch(target)
        return self.fetched[target]

    def _fetch(self, target: _Target) -> tuple[Node, Found | None]:
        owner, repo = target.owner, target.repo
        kind, path = _before_reading(target)
        sha: str | None = None
        found: Found
        try:
            sha = self.gh.resolve_ref(owner, repo, target.ref)
            if target.reusable:
                text = self.gh.get_file(owner, repo, sha, path)
                found = parse_workflow(text, file=node_id(owner, repo, sha, path))
            else:
                path, text = self.gh.get_action(owner, repo, sha, target.path)
                action = parse_action(text, file=node_id(owner, repo, sha, path))
                found, kind = action, _action_kind(action.using)
        except Inaccessible as e:
            reason = str(e)
            if target.locked:
                reason = (
                    f"the lock pins {_repo(owner, repo)}@{target.ref[:7]}, which cannot be read. "
                    "The run may fail to start"
                )
            elif target.workspace:
                # Here a 404 usually means the job checked out something else.
                reason = (
                    f"./{target.path} is not in {_repo(owner, repo)}@{target.ref[:7]}. "
                    "./ actions come from the job's workspace, which may hold another checkout"
                )
            return _failed(target, sha, (kind, path), "inaccessible", reason), None
        except ApiError as e:
            return _failed(target, sha, (kind, path), "api_error", e), None
        except ParseError as e:
            return _failed(target, sha, (kind, path), "parse_error", e), None

        node = Node(
            id=node_id(owner, repo, sha, path),
            kind=kind,
            repo=_repo(owner, repo),
            sha=sha,
            path=path,
        )
        return node, found


def _failed(
    target: _Target,
    sha: str | None,
    kind_path: tuple[NodeKind, str],
    status: NodeStatus,
    error: Exception | str,
) -> Node:
    kind, path = kind_path
    # Without a SHA the ref stands in, so the failed node still has a stable id.
    return Node(
        id=node_id(target.owner, target.repo, sha or target.ref, path),
        kind=kind,
        repo=_repo(target.owner, target.repo),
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


def _before_reading(target: _Target) -> tuple[NodeKind, str]:
    """Kind and path of a target's node, before its file is read."""
    if target.reusable:
        return "reusable", target.path or ""
    # The real file may be action.yaml; this name is kept only if it is never read.
    directory = (target.path or "").strip("/")
    return "action", f"{directory}/action.yml" if directory else "action.yml"


def _at(node: Node) -> str:
    return f"{node.repo}@{node.sha}"


def _action_kind(using: str) -> NodeKind:
    if using == "composite":
        return "composite"
    if using == "docker":
        return "docker"
    return "node"
