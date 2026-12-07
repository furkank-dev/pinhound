import pytest

from pinhound.parser.errors import ParseError
from pinhound.parser.workflow import parse_workflow

WORKFLOW = """\
on: push
jobs:
  build:
    runs-on: ubuntu-latest
    container: node:20
    services:
      db:
        image: postgres:16
      cache: redis:7
    steps:
      - uses: actions/checkout@v4
      - run: echo hi
      - uses: >-
          docker://alpine:3.8
  call:
    uses: tox-dev/workflow/.github/workflows/reusable-tox.yml@1bb9615
  local:
    uses: ./.github/workflows/lint.yml
"""


def test_finds_every_uses_with_its_line() -> None:
    found = parse_workflow(WORKFLOW, file="ci.yml")
    assert [(r.line, r.kind, r.raw) for r in found.refs] == [
        (11, "action", "actions/checkout@v4"),
        (13, "docker_uses", "docker://alpine:3.8"),
        (16, "reusable", "tox-dev/workflow/.github/workflows/reusable-tox.yml@1bb9615"),
        (18, "local_reusable", "./.github/workflows/lint.yml"),
    ]
    assert {r.file for r in found.refs} == {"ci.yml"}


def test_finds_every_image_with_its_line() -> None:
    found = parse_workflow(WORKFLOW, file="ci.yml")
    assert [(i.line, i.source, i.name, i.tag) for i in found.images] == [
        (13, "docker_uses", "alpine", "3.8"),
        (5, "job_container", "node", "20"),
        (8, "service", "postgres", "16"),
        (9, "service", "redis", "7"),
    ]


def test_value_on_the_next_line_reports_the_key_line() -> None:
    text = "jobs:\n  a:\n    steps:\n      - uses:\n          actions/checkout@v4\n"
    (ref,) = parse_workflow(text, file="ci.yml").refs
    assert ref.line == 4


def test_container_with_an_expression_is_dynamic() -> None:
    text = "jobs:\n  a:\n    container:\n      image: ${{ matrix.image }}\n"
    (image,) = parse_workflow(text, file="ci.yml").images
    assert image.dynamic
    assert image.line == 4


def test_job_without_steps_or_uses_is_fine() -> None:
    found = parse_workflow("jobs:\n  a:\n    runs-on: ubuntu-latest\n", file="ci.yml")
    assert found.refs == []
    assert found.images == []


@pytest.mark.parametrize(
    ("text", "message", "line"),
    [
        ("jobs: [1,\n", "invalid YAML", 2),
        ("jobs:\n  a: {}\n  a: {}\n", "invalid YAML", 3),
        ("- just\n- a list\n", "must be a mapping", None),
        ("on: push\n", "no jobs", None),
        ("jobs:\n  a: 5\n", "a must be a mapping", 2),
        ("jobs:\n  a:\n    steps: x\n", "steps must be a list", 3),
        ("jobs:\n  a:\n    steps:\n      - echo\n", "each step must be a mapping", 3),
        ("jobs:\n  a:\n    steps:\n      - uses: 12\n", "uses must be a string", 4),
        ("jobs:\n  a:\n    container:\n      ports: [80]\n", "container has no image", 3),
        ("jobs:\n  a:\n    uses: actions/checkout@v4\n", "must be a file in", 3),
    ],
)
def test_rejected(text: str, message: str, line: int | None) -> None:
    with pytest.raises(ParseError, match=message) as caught:
        parse_workflow(text, file="ci.yml")
    assert caught.value.line == line
