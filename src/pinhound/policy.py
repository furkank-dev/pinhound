"""Give each edge of a graph a verdict, a reason code and warnings."""

from dataclasses import dataclass

from pinhound.model import Edge, Node, Verdict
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
