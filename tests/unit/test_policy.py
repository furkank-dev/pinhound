from pinhound.model import Edge, Graph, ImageRef, Node, Ref
from pinhound.policy import chains, judge, worst
from pinhound.rules import CODES, RULES

ROOT = "root/app@" + "1" * 40 + ":.github/workflows/ci.yml"
CALLEE = "lib/wf@" + "2" * 40 + ":.github/workflows/build.yml"
SHA_A = "a" * 40
SHA_B = "b" * 40


def ref(raw: str, kind: str = "action", ref_type: str = "symbolic", line: int = 5) -> Ref:
    return Ref.model_validate(
        {"raw": raw, "kind": kind, "ref_type": ref_type, "file": ROOT, "line": line}
    )


def target(status: str = "ok") -> Node:
    return Node.model_validate({"id": "t", "kind": "action", "status": status})


def edge(raw: str = "x/y@v1", src: str = ROOT, **fields: object) -> Edge:
    kind = fields.pop("kind", "action")
    ref_type = fields.pop("ref_type", "symbolic")
    owner = src.partition(":")[0] if kind == "action" else None
    return Edge.model_validate(
        {
            "src": src,
            "dst": "t",
            "ref": ref(raw, str(kind), str(ref_type)),
            "boundary": True,
            "lock_owner": owner,
            **fields,
        }
    )


def image(raw: str, **fields: object) -> Edge:
    img = ImageRef.model_validate(
        {"raw": raw, "name": raw, "source": "job_container", "file": ROOT, "line": 3, **fields}
    )
    return Edge(src=ROOT, dst="t", image=img, boundary=False)


def code(e: Edge, status: str = "ok") -> str:
    return judge(e, target(status), ROOT).code


def test_every_rule_has_a_code() -> None:
    assert {c for c, _ in RULES} == set(CODES)


def test_full_sha_and_same_commit_are_g1() -> None:
    assert code(edge("x/y@" + SHA_A, ref_type="sha40")) == "G1"
    assert code(edge("./local", kind="local_action", ref_type="none")) == "G1"


def test_lock_covers_moving_ref() -> None:
    e = edge(coverage="covered", locked_sha=SHA_A, resolved_sha=SHA_A)
    assert judge(e, target(), ROOT).verdict == "safe"
    assert code(e) == "G2"


def test_lock_on_another_commit_warns_w4() -> None:
    e = edge(coverage="covered", locked_sha=SHA_A, resolved_sha=SHA_B)
    assert judge(e, target(), ROOT).warnings == ("W4",)


def test_moving_ref_in_root_is_a1() -> None:
    assert code(edge(coverage="no_lock")) == "A1"
    assert code(edge(coverage="not_covered")) == "A1"


def test_short_sha_is_a2() -> None:
    assert code(edge("x/y@abc1234", ref_type="short_sha", coverage="no_lock")) == "A2"


def test_blind_spot_without_lock_is_a4() -> None:
    assert code(edge(src=CALLEE, coverage="no_lock")) == "A4"


def test_blind_spot_with_lock_is_a5() -> None:
    assert code(edge(src=CALLEE, coverage="not_covered")) == "A5"


def test_reusable_call_is_judged_by_the_calling_file() -> None:
    # No lock owner on a reusable call: from the root it is A1, from a callee A4/A5.
    call = {"kind": "reusable", "coverage": "not_covered"}
    assert code(edge("x/y/.github/workflows/a.yml@v1", **call)) == "A1"
    assert code(edge("x/y/.github/workflows/a.yml@v1", src=CALLEE, **call)) == "A5"


def test_images() -> None:
    assert code(image("alpine@sha256:ab", digest="sha256:ab")) == "G3"
    assert code(image("node:20", tag="20")) == "A3"
    assert code(image("${{ matrix.image }}", dynamic=True)) == "B4"


def test_failed_target_wins_over_pin() -> None:
    pinned = edge("x/y@" + SHA_A, ref_type="sha40")
    assert code(pinned, "inaccessible") == "B1"
    assert code(pinned, "api_error") == "B2"
    assert code(pinned, "parse_error") == "B3"
    assert code(pinned, "limit") == "B5"


def test_unreadable_lock_warns_w2_and_falls_back_to_sha_rule() -> None:
    e = edge(src=CALLEE, coverage="unreadable")
    assert (code(e), judge(e, target(), ROOT).warnings) == ("A4", ("W2",))


def test_locked_commit_that_cannot_be_read() -> None:
    e = edge(coverage="covered", locked_sha=SHA_A)
    j = judge(e, target("inaccessible"), ROOT)
    assert (j.code, j.warnings) == ("B1", ("W6",))


def test_lock_wins_over_short_sha() -> None:
    e = edge("x/y@abc1234", ref_type="short_sha", coverage="covered", locked_sha=SHA_A)
    assert code(e) == "G2"


def test_worst_verdict() -> None:
    assert worst(["safe", "unknown", "exposed"]) == "exposed"
    assert worst(["safe", "unknown"]) == "unknown"
    assert worst([]) == "safe"


def link(src: str, dst: str, *, pinned: bool = False, cycle: bool = False, line: int = 5) -> Edge:
    """A pinned edge is G1; a moving one is A1, since the root's lock owns it and has no lock."""
    raw, ref_type = ("x/y@" + SHA_A, "sha40") if pinned else ("x/y@v1", "symbolic")
    return Edge(
        src=src,
        dst=dst,
        ref=ref(raw, ref_type=ref_type, line=line),
        boundary=True,
        lock_owner=ROOT.partition(":")[0],
        coverage=None if pinned else "no_lock",
        cycle=cycle,
    )


def graph(*edges: Edge, failed: str = "") -> Graph:
    ids = sorted({ROOT} | {e.dst for e in edges})
    status = {i: "inaccessible" if i == failed else "ok" for i in ids}
    return Graph(
        nodes=[Node.model_validate({"id": i, "kind": "action", "status": status[i]}) for i in ids],
        edges=list(edges),
    )


def test_chain_takes_its_worst_edge_and_the_first_one_is_weakest() -> None:
    g = graph(link(ROOT, "a", pinned=True), link("a", "b", line=7), link("b", "c", line=9))
    (chain,) = chains(g, ROOT)
    assert chain.verdict == "exposed"
    assert chain.weakest == "a:7"
    assert chain.path == [ROOT + ":5", "a:7", "b:9"]


def test_exposed_beats_unknown_below_it() -> None:
    (chain,) = chains(graph(link(ROOT, "a"), link("a", "b", pinned=True), failed="b"), ROOT)
    assert chain.verdict == "exposed"
    assert chain.weakest == ROOT + ":5"


def test_unknown_chain() -> None:
    (chain,) = chains(graph(link(ROOT, "a", pinned=True), failed="a"), ROOT)
    assert chain.verdict == "unknown"


def test_safe_chain_points_at_its_first_edge() -> None:
    (chain,) = chains(graph(link(ROOT, "a", pinned=True), link("a", "b", pinned=True)), ROOT)
    assert (chain.verdict, chain.weakest) == ("safe", ROOT + ":5")


def test_each_leaf_is_its_own_chain() -> None:
    g = graph(link(ROOT, "a", pinned=True), link("a", "b"), link("a", "c", pinned=True))
    assert sorted(c.verdict for c in chains(g, ROOT)) == ["exposed", "safe"]


def test_cycle_ends_the_chain() -> None:
    g = graph(link(ROOT, "a", pinned=True), link("a", ROOT, pinned=True, cycle=True))
    assert len(chains(g, ROOT)) == 1
