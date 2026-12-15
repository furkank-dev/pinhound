import base64

import httpx

from pinhound.github.api import GitHub
from pinhound.github.cache import Cache
from pinhound.github.client import Client
from pinhound.resolver import resolve

SHAS = {"main": "1" * 40, "v1": "2" * 40, "v2": "3" * 40}

FILES = {
    "root/app/.github/workflows/ci.yml": """\
jobs:
  a:
    uses: lib/flows/.github/workflows/build.yml@v1
  b:
    uses: lib/flows/.github/workflows/build.yml@v1
""",
    "lib/flows/.github/workflows/build.yml": """\
on: workflow_call
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: lib/setup@main
      - uses: ./local
""",
    "lib/setup/action.yml": """\
runs:
  using: composite
  steps:
    - uses: lib/setup@main
""",
}


def handler(request: httpx.Request) -> httpx.Response:
    parts = request.url.path.split("/")
    owner, repo = parts[2], parts[3]
    if parts[4] == "commits":
        return httpx.Response(200, text=SHAS[parts[5]])
    path = "/".join(parts[5:])
    text = FILES.get(f"{owner}/{repo}/{path}")
    if text is None:
        return httpx.Response(404)
    content = base64.b64encode(text.encode()).decode()
    return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": content})


def make_github() -> GitHub:
    return GitHub(Client(transport=httpx.MockTransport(handler)), Cache())


def test_graph_of_a_small_chain() -> None:
    graph = resolve(make_github(), "root", "app", ".github/workflows/ci.yml", "main")
    assert [(n.id, n.kind) for n in graph.nodes] == [
        (f"lib/flows@{'2' * 40}:.github/workflows/build.yml", "reusable"),
        (f"lib/setup@{'1' * 40}:action.yml", "composite"),
        (f"root/app@{'1' * 40}:.github/workflows/ci.yml", "workflow"),
    ]
    assert [(e.src.split("@")[0], e.dst.split("@")[0], e.boundary) for e in graph.edges] == [
        ("lib/flows", "lib/setup", True),
        ("lib/setup", "lib/setup", False),
        ("root/app", "lib/flows", True),
        ("root/app", "lib/flows", True),
    ]


def test_each_node_is_fetched_once() -> None:
    gh = make_github()
    resolve(gh, "root", "app", ".github/workflows/ci.yml", "main")
    requests = [line.split()[2] for line in gh.client.log.lines if line.split()[3] != "cache"]
    assert len(requests) == len(set(requests))


BROKEN = {
    "root/app/.github/workflows/ci.yml": """\
jobs:
  a:
    runs-on: ubuntu-latest
    steps:
      - uses: gone/away@v1
      - uses: lib/broken@v1
      - uses: lib/setup@main
""",
    "lib/broken/action.yml": "runs: [not, a, mapping",
    "lib/setup/action.yml": "runs:\n  using: node20\n  main: index.js\n",
}


def broken_handler(request: httpx.Request) -> httpx.Response:
    parts = request.url.path.split("/")
    owner, repo = parts[2], parts[3]
    if owner == "gone":
        return httpx.Response(404)
    if parts[4] == "commits":
        return httpx.Response(200, text=SHAS[parts[5]])
    text = BROKEN.get(f"{owner}/{repo}/{'/'.join(parts[5:])}")
    if text is None:
        return httpx.Response(404)
    content = base64.b64encode(text.encode()).decode()
    return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": content})


def test_a_failed_node_does_not_stop_the_walk() -> None:
    gh = GitHub(Client(transport=httpx.MockTransport(broken_handler)), Cache())
    graph = resolve(gh, "root", "app", ".github/workflows/ci.yml", "main")
    status = {n.id.split("@")[0]: (n.kind, n.status) for n in graph.nodes}
    assert status == {
        "gone/away": ("action", "inaccessible"),
        "lib/broken": ("action", "parse_error"),
        "lib/setup": ("node", "ok"),
        "root/app": ("workflow", "ok"),
    }
    assert len(graph.edges) == 3


def test_a_node_without_a_sha_is_named_by_its_ref() -> None:
    gh = GitHub(Client(transport=httpx.MockTransport(broken_handler)), Cache())
    graph = resolve(gh, "root", "app", ".github/workflows/ci.yml", "main")
    gone = next(n for n in graph.nodes if n.repo == "gone/away")
    assert (gone.id, gone.sha) == ("gone/away@v1:action.yml", None)
    assert gone.error is not None
    assert "404" in gone.error
