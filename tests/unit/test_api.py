import base64

import httpx
import pytest

from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.cache import Cache
from pinhound.github.client import Client

SHA = "a1d9456f2c918350aad586bae2fb0ba40df81ed6"


def make_github(transport: httpx.MockTransport) -> GitHub:
    return GitHub(Client(transport=transport, sleep=lambda s: None), Cache())


def test_branch_resolves_to_sha() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(200, text=SHA)))
    assert gh.resolve_ref("furkank-dev", "ag-rt-inner", "main") == SHA


def test_second_lookup_comes_from_the_cache() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(200, text=SHA)))
    gh.resolve_ref("o", "r", "main")
    gh.resolve_ref("o", "r", "main")
    assert [line.split()[-2] for line in gh.client.log.lines] == ["200", "cache"]


def test_full_sha_needs_no_request() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(500)))
    assert gh.resolve_ref("o", "r", SHA.upper()) == SHA
    assert gh.client.log.lines == []


def test_unknown_ref_is_inaccessible() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(422)))
    with pytest.raises(Inaccessible) as e:
        gh.resolve_ref("o", "r", "nope")
    assert e.value.code == "B1"


def file_json(text: str) -> dict[str, str]:
    return {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(text.encode()).decode(),
    }


def test_get_file_decodes_base64() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(200, json=file_json("runs: x"))))
    assert gh.get_file("o", "r", SHA, "action.yml") == "runs: x"


def test_action_yaml_is_the_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/action.yml"):
            return httpx.Response(404)
        return httpx.Response(200, json=file_json("runs: y"))

    gh = make_github(httpx.MockTransport(handler))
    assert gh.get_action("o", "r", SHA, "sub") == ("sub/action.yaml", "runs: y")


def test_big_file_comes_from_the_blobs_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "/git/blobs/" in request.url.path:
            return httpx.Response(200, json=file_json("big"))
        return httpx.Response(200, json={"type": "file", "encoding": "none", "sha": "b1"})

    gh = make_github(httpx.MockTransport(handler))
    assert gh.get_file("o", "r", SHA, "big.yml") == "big"
    assert "/repos/o/r/git/blobs/b1" in gh.client.log.lines[-1]


def test_list_workflows_keeps_only_yaml_files() -> None:
    entries = [
        {"name": "ci.yml", "path": ".github/workflows/ci.yml", "type": "file"},
        {"name": "actions.lock", "path": ".github/workflows/actions.lock", "type": "file"},
        {"name": "b.yaml", "path": ".github/workflows/b.yaml", "type": "file"},
    ]
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(200, json=entries)))
    paths = [".github/workflows/b.yaml", ".github/workflows/ci.yml"]
    assert gh.list_workflows("o", "r", SHA) == paths
    assert gh.list_workflows("o", "r", SHA) == paths
    assert gh.client.log.lines[-1].split()[3] == "cache"


def test_repo_without_workflows_folder() -> None:
    gh = make_github(httpx.MockTransport(lambda r: httpx.Response(404)))
    assert gh.list_workflows("o", "r", SHA) == []
