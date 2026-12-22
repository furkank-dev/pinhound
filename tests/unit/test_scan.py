from pinhound.model import Edge, Graph, ImageRef, Node, Ref
from pinhound.scan import edge_state, scan_graph

ROOT = "root/app@" + "1" * 40 + ":.github/workflows/ci.yml"


def ref(raw: str, kind: str = "action", ref_type: str = "symbolic", line: int = 5) -> Ref:
    return Ref.model_validate(
        {"raw": raw, "kind": kind, "ref_type": ref_type, "file": ROOT, "line": line}
    )


def node(id: str, status: str = "ok") -> Node:
    error = None if status == "ok" else "repo is gone"
    return Node.model_validate({"id": id, "kind": "action", "status": status, "error": error})


def test_same_commit_refs_count_as_pinned() -> None:
    for kind in ("local_reusable", "self_action", "self_reusable"):
        edge = Edge(src=ROOT, dst="x", ref=ref("$/x", kind=kind, ref_type="none"), boundary=False)
        assert edge_state(edge) == "pinned"


def test_each_edge_to_a_failed_node_is_unknown() -> None:
    gone = "gone/away@v1:action.yml"
    graph = Graph(
        nodes=[node(ROOT), node(gone, status="inaccessible")],
        edges=[
            Edge(src=ROOT, dst=gone, ref=ref("gone/away@v1", line=5), boundary=True),
            Edge(src=ROOT, dst=gone, ref=ref("gone/away@v1", line=9), boundary=True),
        ],
    )
    hits = scan_graph(graph, ROOT)
    assert [(h.judgement.code, h.edge.line, h.reason) for h in hits] == [
        ("B1", 5, "repo is gone"),
        ("B1", 9, "repo is gone"),
    ]


def image_edge(raw: str, **fields: object) -> Edge:
    image = ImageRef.model_validate(
        {"raw": raw, "name": raw, "source": "job_container", "file": ROOT, "line": 3, **fields}
    )
    return Edge(src=ROOT, dst=f"image:{raw}", image=image, boundary=False)


def test_image_state() -> None:
    assert edge_state(image_edge("node:20", tag="20")) == "moving"
    assert edge_state(image_edge("node@sha256:ab", digest="sha256:ab")) == "pinned"
    assert edge_state(image_edge("${{ matrix.image }}", dynamic=True)) == "unknown"
