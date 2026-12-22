"""Reason codes and the ordered rules that give an edge its verdict."""

from collections.abc import Callable
from dataclasses import dataclass

from pinhound.model import Edge, Node, Verdict

# What each code means. The first letter is the verdict: G safe, A exposed, B unknown.
CODES: dict[str, tuple[Verdict, str]] = {
    "G1": ("safe", "pinned to a full commit SHA"),
    "G2": ("safe", "covered by the lock of the repo that owns it"),
    "G3": ("safe", "image pinned by digest"),
    "A1": ("exposed", "moving ref in the scanned repo, not covered by its lock"),
    "A2": ("exposed", "short SHA, which a branch or tag can shadow"),
    "A3": ("exposed", "image pulled by tag"),
    "A4": ("exposed", "moving ref inside a called repo that has no lock"),
    "A5": ("exposed", "moving ref inside a called repo whose lock does not cover it"),
    "B1": ("unknown", "target could not be read"),
    "B2": ("unknown", "GitHub API error"),
    "B3": ("unknown", "target could not be parsed"),
    "B4": ("unknown", "image name is only known when the job runs"),
    "B5": ("unknown", "depth or file limit reached"),
}

WARNINGS: dict[str, str] = {
    "W2": "lock not used, only the SHA counts",
    "W4": "the lock pins another commit than the ref points to today",
    "W5": "the edge closes a cycle",
    "W6": "the commit the lock pins cannot be read",
}

# Read from a commit that is already fixed: the file's own, or for "./x" the
# one checked out into the workspace.
SAME_COMMIT = {"local_action", "local_reusable", "self_action", "self_reusable"}


@dataclass(frozen=True)
class Facts:
    edge: Edge
    target: Node
    # The lock that should cover the edge belongs to a called repo, not the scanned one.
    beyond: bool


def inaccessible(f: Facts) -> bool:
    return f.target.status == "inaccessible"


def api_error(f: Facts) -> bool:
    return f.target.status == "api_error"


def parse_error(f: Facts) -> bool:
    return f.target.status == "parse_error"


def dynamic_image(f: Facts) -> bool:
    return f.edge.image is not None and f.edge.image.dynamic


def over_limit(f: Facts) -> bool:
    return f.target.status == "limit"


def full_sha(f: Facts) -> bool:
    ref = f.edge.ref
    return ref is not None and (ref.kind in SAME_COMMIT or ref.ref_type == "sha40")


def locked(f: Facts) -> bool:
    return f.edge.coverage == "covered"


def digest(f: Facts) -> bool:
    return f.edge.image is not None and f.edge.image.digest is not None


def image_tag(f: Facts) -> bool:
    # No tag at all means latest, which moves too.
    return f.edge.image is not None


def short_sha(f: Facts) -> bool:
    return f.edge.ref is not None and f.edge.ref.ref_type == "short_sha"


def beyond_without_lock(f: Facts) -> bool:
    # An unread lock falls back to the SHA rule, which here means the same as no lock.
    return f.beyond and f.edge.coverage != "not_covered"


def beyond_not_covered(f: Facts) -> bool:
    return f.beyond


def moving_in_root(f: Facts) -> bool:
    return True


# The first rule that matches wins, so the order matters: a ref we could not
# follow is unknown even when it is pinned, and a lock wins over a short SHA.
RULES: list[tuple[str, Callable[[Facts], bool]]] = [
    ("B1", inaccessible),
    ("B2", api_error),
    ("B3", parse_error),
    ("B4", dynamic_image),
    ("B5", over_limit),
    ("G1", full_sha),
    ("G2", locked),
    ("G3", digest),
    ("A3", image_tag),
    ("A2", short_sha),
    ("A4", beyond_without_lock),
    ("A5", beyond_not_covered),
    ("A1", moving_in_root),
]
