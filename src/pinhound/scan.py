"""Find refs in a resolved graph that are moving or could not be checked."""

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from pinhound.model import Edge, Graph

Rule = Literal["unpinned", "hidden-unpinned", "unknown"]
State = Literal["pinned", "moving", "unknown"]

# These are read from a commit that is already fixed: the file's own, or for
# "./x" the one checked out into the workspace.
SAME_COMMIT = {"local_action", "local_reusable", "self_action", "self_reusable"}


def edge_state(edge: Edge) -> State:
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
    rule: Rule
    edge: Edge
    # Edges from the root down to the file that holds the ref.
    via: list[Edge]
    # Set for "unknown": why the target could not be read.
    reason: str | None = None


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

        state = edge_state(edge)
        if state == "moving":
            rule: Rule = "unpinned" if edge.src == root else "hidden-unpinned"
            hits.append(Hit(rule, edge, via))
        elif state == "unknown":
            hits.append(Hit("unknown", edge, via, "the image name is only known when the job runs"))
        target = status[edge.dst]
        # Each failed node is reported once, on the edge that reached it first.
        if target.status != "ok" and reached_by.get(edge.dst) == edge:
            hits.append(Hit("unknown", edge, via, target.error))
    return hits
