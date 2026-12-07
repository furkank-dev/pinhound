import pytest

from pinhound.parser.action import parse_action
from pinhound.parser.errors import ParseError

COMPOSITE = """\
name: setup
runs:
  using: composite
  steps:
    - run: echo start
      shell: bash
    - uses: reviewdog/action-setup@v1
    - uses: ./sub/helper
"""


def test_composite_steps() -> None:
    action = parse_action(COMPOSITE, file="action.yml")
    assert action.using == "composite"
    assert [(r.line, r.kind, r.raw) for r in action.refs] == [
        (7, "action", "reviewdog/action-setup@v1"),
        (8, "local_action", "./sub/helper"),
    ]
    assert action.dockerfile is None


def test_docker_action_with_an_image() -> None:
    text = "runs:\n  using: docker\n  image: docker://alpine:3.8\n"
    action = parse_action(text, file="action.yml")
    (image,) = action.images
    assert (image.source, image.name, image.tag, image.line) == ("action_image", "alpine", "3.8", 3)
    assert action.dockerfile is None


def test_docker_action_with_a_dockerfile() -> None:
    action = parse_action("runs:\n  using: docker\n  image: Dockerfile\n", file="action.yml")
    assert action.dockerfile == "Dockerfile"
    assert action.images == []


def test_node_action_has_no_dependencies() -> None:
    action = parse_action("runs:\n  using: node24\n  main: index.js\n", file="action.yml")
    assert (action.using, action.refs, action.images) == ("node24", [], [])


@pytest.mark.parametrize(
    ("text", "message", "line"),
    [
        ("- a\n", "must be a mapping", None),
        ("name: x\n", "has no runs", None),
        ("runs:\n  main: index.js\n", "has no using", 1),
        ("runs:\n  using: composite\n", "has no steps", 1),
        ("runs:\n  using: docker\n", "has no image", 1),
        ("runs:\n  using: python\n", "unknown runs.using", 2),
    ],
)
def test_rejected(text: str, message: str, line: int | None) -> None:
    with pytest.raises(ParseError, match=message) as caught:
        parse_action(text, file="action.yml")
    assert caught.value.line == line
