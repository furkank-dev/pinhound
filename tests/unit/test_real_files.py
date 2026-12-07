from pathlib import Path

import pytest

from pinhound.parser.action import parse_action
from pinhound.parser.workflow import parse_workflow

REAL = Path(__file__).parent.parent / "fixtures" / "real"

TOX = "tox-dev/workflow/.github/workflows/reusable-tox.yml"


def refs_in(path: str) -> list[tuple[int, str, str | None, str]]:
    found = parse_workflow((REAL / path).read_text(), file=path)
    return [(r.line, r.kind, r.owner, r.ref_type) for r in found.refs]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            "ansible/ansible-builder/.github/workflows/ci.yml",
            [
                (58, "reusable", "tox-dev", "sha40"),
                (114, "reusable", "tox-dev", "sha40"),
                (172, "action", "re-actors", "symbolic"),
            ],
        ),
        (
            "aquaproj/aqua/.github/workflows/release.yaml",
            [(9, "reusable", "suzuki-shunsuke", "sha40")],
        ),
        (
            "auth0/go-jwt-middleware/.github/workflows/sca_scan.yml",
            [(14, "reusable", "auth0", "sha40")],
        ),
        (
            "furkank-dev/ag-rt-caller/.github/workflows/ci.yml",
            [(9, "reusable", "furkank-dev", "sha40")],
        ),
        (
            "furkank-dev/ag-rt-callee/.github/workflows/reusable.yml",
            [(14, "action", "furkank-dev", "symbolic")],
        ),
        (
            "furkank-dev/ag-rt-t-caller/.github/workflows/ci.yml",
            [(5, "reusable", "furkank-dev", "sha40")],
        ),
        (
            "furkank-dev/ag-rt-t-b/.github/workflows/b.yml",
            [(6, "reusable", "furkank-dev", "symbolic")],
        ),
        (
            "furkank-dev/ag-rt-t-d/.github/workflows/d.yml",
            [(9, "action", "furkank-dev", "symbolic")],
        ),
    ],
)
def test_real_workflow(path: str, expected: list[tuple[int, str, str, str]]) -> None:
    assert refs_in(path) == expected


def test_trailing_comment_is_not_part_of_the_ref() -> None:
    # The pinned line ends with "# yamllint disable-line ...".
    found = parse_workflow(
        (REAL / "ansible/ansible-builder/.github/workflows/ci.yml").read_text(), file="ci.yml"
    )
    first = found.refs[0]
    assert f"{first.owner}/{first.repo}/{first.path}" == TOX
    assert first.ref == "1bb961580e20073f66ccb9024f248357f8c8fecb"


def test_real_composite_action_without_uses() -> None:
    action = parse_action(
        (REAL / "furkank-dev/ag-rt-inner/action.yml").read_text(), file="action.yml"
    )
    assert (action.using, action.refs, action.images) == ("composite", [], [])
