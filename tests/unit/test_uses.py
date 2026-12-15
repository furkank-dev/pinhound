"""Most valid inputs are taken from zizmor's github-actions-models tests
(src/common.rs, `test_uses_parses`, MIT)."""

import pytest

from pinhound.model import Ref
from pinhound.parser.errors import ParseError
from pinhound.parser.uses import parse_uses, ref_type

SHA = "8f4b7f84864484a7bf31766abe9204da3cbe65b3"


def step(raw: str) -> Ref:
    return parse_uses(raw, file="ci.yml", line=7, job_level=False)


def job(raw: str) -> Ref:
    return parse_uses(raw, file="ci.yml", line=7, job_level=True)


def test_action_pinned_to_full_sha() -> None:
    ref = step(f"actions/checkout@{SHA}")
    assert (ref.kind, ref.owner, ref.repo, ref.path) == ("action", "actions", "checkout", None)
    assert (ref.ref, ref.ref_type) == (SHA, "sha40")
    assert (ref.file, ref.line) == ("ci.yml", 7)


def test_action_in_a_subfolder() -> None:
    ref = step(f"actions/aws/ec2@{SHA}")
    assert (ref.owner, ref.repo, ref.path) == ("actions", "aws", "ec2")


def test_deep_subfolder_stays_in_path() -> None:
    ref = step(f"example/foo/bar/baz/quux@{SHA}")
    assert (ref.owner, ref.repo, ref.path) == ("example", "foo", "bar/baz/quux")


def test_tag_is_symbolic() -> None:
    assert step("actions/checkout@v4").ref_type == "symbolic"


def test_hex_shorter_than_seven_is_symbolic() -> None:
    assert step("actions/checkout@abcd").ref_type == "symbolic"


def test_short_sha() -> None:
    assert step("tox-dev/workflow@1bb9615").ref_type == "short_sha"


def test_surrounding_whitespace_is_dropped() -> None:
    ref = step("\nactions/checkout@v4  \n")
    assert ref.raw == "actions/checkout@v4"
    assert ref.ref == "v4"


def test_reusable_workflow() -> None:
    ref = job("tox-dev/workflow/.github/workflows/reusable-tox.yml@1bb9615")
    assert ref.kind == "reusable"
    assert ref.path == ".github/workflows/reusable-tox.yml"


def test_local_action() -> None:
    ref = step("./.github/actions/hello-world-action")
    assert (ref.kind, ref.path, ref.ref_type) == (
        "local_action",
        ".github/actions/hello-world-action",
        "none",
    )


def test_local_reusable_workflow() -> None:
    ref = job("./.github/workflows/build.yaml")
    assert (ref.kind, ref.path) == ("local_reusable", ".github/workflows/build.yaml")


def test_self_repository_action() -> None:
    ref = step("$/.github/actions/hello-world-action")
    assert (ref.kind, ref.path, ref.ref, ref.ref_type) == (
        "self_action",
        ".github/actions/hello-world-action",
        None,
        "none",
    )


def test_docker_step() -> None:
    ref = step("docker://alpine:3.8")
    assert (ref.kind, ref.path, ref.ref) == ("docker_uses", "alpine:3.8", None)


def test_uppercase_full_sha_is_still_a_sha() -> None:
    assert ref_type(SHA.upper()) == "sha40"


@pytest.mark.parametrize(
    ("raw", "job_level", "message"),
    [
        ("", False, "empty uses"),
        ("actions/checkout", False, "exactly one @"),
        (f"actions/checkout@{SHA}@v1", False, "exactly one @"),
        ("actions/checkout@", False, "missing ref"),
        (f"checkout@{SHA}", False, "owner/repo"),
        ("actions/checkout/@v4", False, "empty path"),
        ("actions/checkout@${{ inputs.ref }}", False, "expressions"),
        ("$/.github/actions/hello@v1", False, "cannot have an @ref"),
        ("$/", False, "empty path"),
        ("./", False, "empty path"),
        ("$/build", True, "must be a file in .github/workflows/"),
        ("docker://alpine", True, "cannot use a docker image"),
        ("actions/checkout@v4", True, "must be a file in .github/workflows/"),
        ("./scripts/build.yml", True, "must be a file in .github/workflows/"),
    ],
)
def test_rejected(raw: str, job_level: bool, message: str) -> None:
    with pytest.raises(ParseError, match=message) as caught:
        parse_uses(raw, file="ci.yml", line=7, job_level=job_level)
    assert str(caught.value).startswith("ci.yml:7: ")
