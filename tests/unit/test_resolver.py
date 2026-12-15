import base64

import httpx

from pinhound.github.api import GitHub
from pinhound.github.cache import Cache
from pinhound.github.client import Client
from pinhound.resolver import Limits, resolve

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
    # "./local" in lib/flows is read from the workspace, which holds root/app.
    "root/app/local/action.yml": "runs:\n  using: node20\n  main: index.js\n",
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
        (f"root/app@{'1' * 40}:local/action.yml", "node"),
    ]
    assert [(e.src.split("@")[0], e.dst.split("@")[0], e.boundary) for e in graph.edges] == [
        ("lib/flows", "lib/setup", True),
        ("lib/flows", "root/app", True),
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


def test_self_call_is_marked_as_a_cycle() -> None:
    graph = resolve(make_github(), "root", "app", ".github/workflows/ci.yml", "main")
    cycles = [(e.src.split("@")[0], e.dst.split("@")[0]) for e in graph.edges if e.cycle]
    assert cycles == [("lib/setup", "lib/setup")]


def chain_github(length: int) -> GitHub:
    """lib/a0 calls lib/a1, which calls lib/a2, and so on."""
    files = {
        "root/app/.github/workflows/ci.yml": "jobs:\n  a:\n    steps:\n      - uses: lib/a0@main\n"
    }
    for i in range(length):
        files[f"lib/a{i}/action.yml"] = (
            f"runs:\n  using: composite\n  steps:\n    - uses: lib/a{i + 1}@main\n"
        )

    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        if parts[4] == "commits":
            return httpx.Response(200, text=SHAS["main"])
        text = files.get("/".join(parts[2:4] + parts[5:]))
        if text is None:
            return httpx.Response(404)
        content = base64.b64encode(text.encode()).decode()
        return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": content})

    return GitHub(Client(transport=httpx.MockTransport(handler)), Cache())


def test_depth_limit_stops_the_walk() -> None:
    graph = resolve(
        chain_github(5), "root", "app", ".github/workflows/ci.yml", "main", Limits(max_depth=3)
    )
    limited = [n for n in graph.nodes if n.status == "limit"]
    assert [n.repo for n in limited] == ["lib/a3"]
    assert limited[0].error == "deeper than the depth limit (3)"
    # Nothing below the limit is fetched.
    assert all(n.repo != "lib/a4" for n in graph.nodes)


def test_lock_owner_follows_the_file_that_uses_the_action() -> None:
    graph = resolve(make_github(), "root", "app", ".github/workflows/ci.yml", "main")
    owners = {(e.src.split("@")[0], e.raw): e.lock_owner for e in graph.edges}
    flows = f"lib/flows@{'2' * 40}"
    assert owners == {
        # A reusable call is in no lock.
        ("root/app", "lib/flows/.github/workflows/build.yml@v1"): None,
        # Inside the called workflow, its own repo's lock counts.
        ("lib/flows", "lib/setup@main"): flows,
        ("lib/flows", "./local"): None,
        # An action's own dependencies go into the same lock as the action.
        ("lib/setup", "lib/setup@main"): flows,
    }


def test_images_become_leaf_nodes() -> None:
    digest = "sha256:" + "a" * 64
    files = {
        "root/app/.github/workflows/ci.yml": f"""\
jobs:
  a:
    container: node:20
    services:
      db:
        image: postgres@{digest}
    steps:
      - uses: docker://alpine:3.20
      - uses: docker://alpine:3.20
""",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        if parts[4] == "commits":
            return httpx.Response(200, text=SHAS["main"])
        text = files.get("/".join(parts[2:4] + parts[5:]))
        if text is None:
            return httpx.Response(404)
        content = base64.b64encode(text.encode()).decode()
        return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": content})

    gh = GitHub(Client(transport=httpx.MockTransport(handler)), Cache())
    graph = resolve(gh, "root", "app", ".github/workflows/ci.yml", "main")
    assert [n.id for n in graph.nodes if n.kind == "image"] == [
        "image:alpine:3.20",
        "image:node:20",
        f"image:postgres@{digest}",
    ]
    # Both steps get an edge, even though they share one node.
    assert [(e.line, e.raw) for e in graph.edges] == [
        (3, "node:20"),
        (6, f"postgres@{digest}"),
        (8, "alpine:3.20"),
        (9, "alpine:3.20"),
    ]


def locked_github(locked_sha: str) -> GitHub:
    """root/app uses lib/setup@main, and its own lock pins that to locked_sha."""
    lock = f"""\
version: 'v0.0.3'
workflows:
    '.github/workflows/ci.yml':
        - 'lib/setup@main'
dependencies:
    'lib/setup@main':
        ref: 'main'
        commit: 'sha1-{locked_sha}'
        owner_id: 1
        repo_id: 2
    # gh actions-lock never writes a reusable workflow here; this one checks it is ignored.
    'lib/flows@main':
        ref: 'main'
        commit: 'sha1-{locked_sha}'
        owner_id: 1
        repo_id: 3
"""
    files = {
        f"root/app/{'1' * 40}/.github/workflows/ci.yml": """\
jobs:
  a:
    steps:
      - uses: lib/setup@main
  b:
    uses: lib/flows/.github/workflows/build.yml@main
""",
        f"root/app/{'1' * 40}/.github/workflows/actions.lock": lock,
        f"lib/setup/{'4' * 40}/action.yml": "runs:\n  using: node20\n  main: old.js\n",
        f"lib/setup/{'1' * 40}/action.yml": "runs:\n  using: node24\n  main: new.js\n",
        f"lib/flows/{'1' * 40}/.github/workflows/build.yml": "on: workflow_call\n",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        parts = request.url.path.split("/")
        if parts[4] == "commits":
            return httpx.Response(200, text=SHAS["main"])
        sha = request.url.params["ref"]
        text = files.get("/".join([*parts[2:4], sha, *parts[5:]]))
        if text is None:
            return httpx.Response(404)
        content = base64.b64encode(text.encode()).decode()
        return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": content})

    return GitHub(Client(transport=httpx.MockTransport(handler)), Cache())


def test_a_locked_action_is_followed_at_the_locked_commit() -> None:
    graph = resolve(locked_github("4" * 40), "root", "app", ".github/workflows/ci.yml", "main")
    edge = next(e for e in graph.edges if e.raw == "lib/setup@main")
    assert edge.coverage == "covered"
    # The runner checks out the locked commit, not where main points today.
    assert edge.dst == f"lib/setup@{'4' * 40}:action.yml"
    assert (edge.locked_sha, edge.resolved_sha) == ("4" * 40, "1" * 40)
    root = next(n for n in graph.nodes if n.kind == "workflow")
    assert root.lock == "present"


def test_a_reusable_call_is_never_covered() -> None:
    graph = resolve(locked_github("4" * 40), "root", "app", ".github/workflows/ci.yml", "main")
    edge = next(e for e in graph.edges if e.ref is not None and e.ref.kind == "reusable")
    assert edge.coverage == "not_covered"


def test_a_locked_commit_that_cannot_be_read() -> None:
    graph = resolve(locked_github("5" * 40), "root", "app", ".github/workflows/ci.yml", "main")
    node = next(n for n in graph.nodes if n.repo == "lib/setup")
    assert node.status == "inaccessible"
    assert node.error is not None
    assert node.error.startswith("the lock pins lib/setup@5555555")


def test_locks_can_be_ignored() -> None:
    gh = locked_github("4" * 40)
    graph = resolve(gh, "root", "app", ".github/workflows/ci.yml", "main", read_locks=False)
    assert all(e.coverage is None for e in graph.edges)
    assert all("actions.lock" not in line for line in gh.client.log.lines)
