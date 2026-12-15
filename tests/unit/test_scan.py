from pinhound.model import Edge, Graph, Node, Ref
from pinhound.scan import edge_state, scan_graph

ROOT = "root/app@" + "1" * 40 + ":.github/workflows/ci.yml"


def ref(raw: str, kind: str = "action", ref_type: str = "symbolic", line: int = 5) -> Ref:
    return Ref.model_validate(
        {"raw": raw, "kind": kind, "ref_type": ref_type, "file": ROOT, "line": line}
    )


def node(id: str, status: str = "ok") -> Node:
    return Node.model_validate({"id": id, "kind": "action", "status": status})


def test_same_commit_refs_count_as_pinned() -> None:
    for kind in ("local_reusable", "self_action", "self_reusable"):
        edge = Edge(src=ROOT, dst="x", ref=ref("$/x", kind=kind, ref_type="none"), boundary=False)
        assert edge_state(edge) == "pinned"


def test_failed_node_is_reported_once() -> None:
    gone = "gone/away@v1:action.yml"
    graph = Graph(
        nodes=[node(ROOT), node(gone, status="inaccessible")],
        edges=[
            Edge(src=ROOT, dst=gone, ref=ref("gone/away@v1", line=5), boundary=True),
            Edge(src=ROOT, dst=gone, ref=ref("gone/away@v1", line=9), boundary=True),
        ],
    )
    hits = scan_graph(graph, ROOT)
    assert [(h.rule, h.edge.ref.line) for h in hits] == [
        ("unpinned", 5),
        ("unknown", 5),
        ("unpinned", 9),
    ]
