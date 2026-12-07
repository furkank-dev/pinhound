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
