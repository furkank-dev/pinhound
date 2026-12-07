"""Find refs in a resolved graph that are not pinned to a full SHA."""

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Literal

from pinhound.model import Edge, Graph

Rule = Literal["unpinned", "hidden-unpinned"]


@dataclass(frozen=True)
class Unpinned:
    rule: Rule
    edge: Edge
    # Edges from the root down to the file that holds the moving ref.
    via: list[Edge]


def find_unpinned(graph: Graph, root: str) -> list[Unpinned]:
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

    found = []
    for edge in graph.edges:
        # A short SHA can be faked by a tag or branch with the same name.
        if edge.ref.ref_type == "sha40":
            continue
        via = []
        node = edge.src
        while node in reached_by:
            via.append(reached_by[node])
            node = reached_by[node].src
        via.reverse()
        rule: Rule = "unpinned" if edge.src == root else "hidden-unpinned"
        found.append(Unpinned(rule, edge, via))
    return found
