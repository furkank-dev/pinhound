"""Find edges in a resolved graph that are exposed or could not be checked."""

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from pinhound.model import Edge, Graph, Node
from pinhound.policy import Judgement, judge
from pinhound.rules import SAME_COMMIT

State = Literal["pinned", "locked", "moving", "unknown"]


def edge_state(edge: Edge) -> State:
    if edge.coverage == "covered":
        return "locked"
    if edge.ref is not None:
        if edge.ref.kind in SAME_COMMIT:
            return "pinned"
        # A short SHA can be faked by a tag or branch with the same name.
        return "pinned" if edge.ref.ref_type == "sha40" else "moving"
    image = edge.image
    if image is None or image.dynamic:
        return "unknown"
    # A tag can be pushed again, a digest is the content itself.
    return "pinned" if image.digest else "moving"


@dataclass(frozen=True)
class Hit:
    judgement: Judgement
    edge: Edge
    # Edges from the root down to the file that holds the ref.
    via: list[Edge]
    # Why the target could not be read, or what the lock said about the ref.
    reason: str | None = None

    @property
    def blind_spot(self) -> bool:
        """Exposed inside a called repo, where pinning your own call does not help."""
        return self.judgement.code in ("A4", "A5")


def scan_graph(graph: Graph, root: str) -> list[Hit]:
    children: dict[str, list[Edge]] = defaultdict(list)
    for edge in graph.edges:
        children[edge.src].append(edge)

    # Breadth first, so each node keeps its shortest path from the root.
    reached_by: dict[str, Edge] = {}
    queue = deque([root])
    seen = {root}
    while queue:
        node = queue.popleft()
        for edge in children[node]:
            if edge.dst not in seen:
                seen.add(edge.dst)
                reached_by[edge.dst] = edge
                queue.append(edge.dst)

    status = {n.id: n for n in graph.nodes}
    hits = []
    for edge in graph.edges:
        via = []
        node = edge.src
        while node in reached_by:
            via.append(reached_by[node])
            node = reached_by[node].src
        via.reverse()

        target = status[edge.dst]
        judgement = judge(edge, target, root)
        if judgement.verdict != "safe":
            hits.append(Hit(judgement, edge, via, reason(judgement.code, edge, target)))
    return hits


def reason(code: str, edge: Edge, target: Node) -> str | None:
    if code == "B4":
        return "the image name is only known when the job runs"
    if code.startswith("B"):
        return target.error
    if code == "A2":
        return "a short SHA can be shadowed by a branch or tag with the same name"
    if code == "A3":
        return "an image tag can be pushed again, only a digest pins it"
    return lock_reason(edge)


def lock_reason(edge: Edge) -> str | None:
    """Why the lock that should cover a moving ref does not."""
    # A reusable call is judged by the lock of the workflow that makes it.
    owner = edge.lock_owner or edge.src.partition(":")[0]
    repo, _, sha = owner.partition("@")
    where = f"{repo}@{sha[:7]}"
    if edge.coverage == "no_lock":
        return f"{where} has no actions.lock"
    if edge.coverage == "unreadable":
        return f"the actions.lock of {where} could not be used, so only the SHA counts"
    if edge.coverage == "not_covered" and edge.ref is not None and edge.ref.kind == "reusable":
        return "a reusable workflow call is never locked, only a full SHA pins it"
    if edge.coverage == "not_covered":
        return f"not in the actions.lock of {where}"
    return None
