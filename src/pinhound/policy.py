"""Give each edge of a graph a verdict, a reason code and warnings, and each chain a verdict."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from pinhound.model import ChainVerdict, Edge, Graph, Node, Verdict
from pinhound.rules import CODES, RULES, SAME_COMMIT, Facts


@dataclass(frozen=True)
class Judgement:
    verdict: Verdict
    code: str
    warnings: tuple[str, ...] = ()


def owner_of(node_id: str) -> str:
    """owner/repo@sha of a node id."""
    return node_id.partition(":")[0]


def judge(edge: Edge, target: Node, root: str) -> Judgement:
    """`root` is the id of the scanned workflow."""
    # A reusable call has no lock owner; the workflow that makes it decides.
    owner = edge.lock_owner or owner_of(edge.src)
    facts = Facts(edge, target, beyond=owner != owner_of(root))
    code = next(code for code, matches in RULES if matches(facts))
    return Judgement(CODES[code][0], code, warnings(edge, target))


def warnings(edge: Edge, target: Node) -> tuple[str, ...]:
    found = []
    if edge.coverage == "unreadable" or (moving(edge) and edge.coverage is None):
        # No coverage on a moving ref means locks were not read at all (--ignore-locks).
        found.append("W2")
    if edge.coverage == "covered" and edge.resolved_sha and edge.resolved_sha != edge.locked_sha:
        found.append("W4")
    if edge.cycle:
        found.append("W5")
    if edge.locked_sha and target.status == "inaccessible":
        found.append("W6")
    return tuple(found)


def moving(edge: Edge) -> bool:
    ref = edge.ref
    return ref is not None and ref.kind not in SAME_COMMIT and ref.ref_type != "sha40"


# A known hole is worse than a ref we could not check.
RANK: dict[Verdict, int] = {"safe": 0, "unknown": 1, "exposed": 2}


def worst(verdicts: Iterable[Verdict]) -> Verdict:
    return max(verdicts, key=RANK.__getitem__, default="safe")


def edge_id(edge: Edge) -> str:
    """Where the edge is written: owner/repo@sha:path:line."""
    return f"{edge.src}:{edge.line}"


def chains(graph: Graph, root: str) -> list[ChainVerdict]:
    """Every path from the root down to a leaf, judged by its worst edge."""
    children: dict[str, list[Edge]] = defaultdict(list)
    for edge in graph.edges:
        children[edge.src].append(edge)
    nodes = {n.id: n for n in graph.nodes}
    verdicts: dict[int, Verdict] = {}

    def verdict(edge: Edge) -> Verdict:
        # The same edge sits on many paths, so judge it once.
        if id(edge) not in verdicts:
            verdicts[id(edge)] = judge(edge, nodes[edge.dst], root).verdict
        return verdicts[id(edge)]

    found: list[ChainVerdict] = []

    def walk(node: str, path: list[Edge], seen: set[str]) -> None:
        for edge in children[node]:
            step = [*path, edge]
            # A cycle edge ends the path; it was followed once already.
            if edge.cycle or edge.dst in seen or not children[edge.dst]:
                found.append(chain_verdict(step, [verdict(e) for e in step]))
            else:
                walk(edge.dst, step, seen | {edge.dst})

    walk(root, [], {root})
    return found


def chain_verdict(path: list[Edge], verdicts: list[Verdict]) -> ChainVerdict:
    result = worst(verdicts)
    # Fixing starts at the first bad edge: everything below it hangs on it.
    weakest = next(e for e, v in zip(path, verdicts, strict=True) if v == result)
    return ChainVerdict(path=[edge_id(e) for e in path], verdict=result, weakest=edge_id(weakest))
