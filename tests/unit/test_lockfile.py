from pathlib import Path

import pytest

from pinhound.lockfile.reader import parse_lock
from pinhound.parser.errors import ParseError

ROOT = Path(__file__).parent.parent.parent
REAL = ROOT / "tests" / "fixtures" / "real" / "furkank-dev"
INNER_LOCKED = "d5faf425208ead5b4205a904eb7d1ca576dbc7d9"

GOOD = """\
version: 'v0.0.3'
workflows:
    '.github/workflows/ci.yml':
        - 'actions/checkout@v7.0.1'
dependencies:
    'actions/checkout@v7.0.1':
        ref: 'v7.0.1'
        commit: 'sha1-3d3c42e5aac5ba805825da76410c181273ba90b1'
        owner_id: 44036562
        repo_id: 197814629
"""


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_lock_of_ag_rt_callee() -> None:
    lock = parse_lock(read(REAL / "ag-rt-callee/.github/workflows/actions.lock"), file="callee")
    assert lock.workflows == {".github/workflows/reusable.yml": ("furkank-dev/ag-rt-inner@main",)}
    entry = lock.get("furkank-dev", "ag-rt-inner", "main")
    assert entry is not None
    # Stored without the sha1- prefix, so it compares with a SHA from the API.
    assert entry.sha == INNER_LOCKED


def test_lock_without_dependencies() -> None:
    # ag-rt-t-b only calls a reusable workflow, which a lock never records.
    lock = parse_lock(read(REAL / "ag-rt-t-b/.github/workflows/actions.lock"), file="t-b")
    assert lock.workflows == {".github/workflows/b.yml": ()}
    assert lock.dependencies == {}


def test_lock_of_this_repo() -> None:
    lock = parse_lock(read(ROOT / ".github/workflows/actions.lock"), file="pinhound")
    assert lock.dependencies
    assert all(len(d.sha) == 40 for d in lock.dependencies.values())


def test_owner_and_repo_ignore_case_but_ref_does_not() -> None:
    lock = parse_lock(GOOD, file="x")
    assert lock.get("Actions", "Checkout", "v7.0.1") is not None
    assert lock.get("actions", "checkout", "V7.0.1") is None


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("v0.0.3", "v0.0.1"), "version 'v0.0.1' is not supported"),
        (("v0.0.3", "v1.0.0"), "version 'v1.0.0' is not supported"),
        (("sha1-3d3c", "sha256-3d3c"), "commit must be sha1-<40 hex>"),
        (
            (
                "'actions/checkout@v7.0.1':\n        ref",
                "'actions/checkout/sub@v7.0.1':\n        ref",
            ),
            "is not owner/repo@ref",
        ),
        (
            ("        repo_id: 197814629\n", "        repo_id: 197814629\n        pinned: true\n"),
            "unknown field 'pinned'",
        ),
        (("        owner_id: 44036562\n", ""), "has no owner_id"),
    ],
)
def test_a_lock_it_does_not_understand_is_rejected(change: tuple[str, str], message: str) -> None:
    old, new = change
    assert old in GOOD
    with pytest.raises(ParseError, match=message):
        parse_lock(GOOD.replace(old, new, 1), file="x")
