from collections.abc import Callable

import httpx
import pytest

from pinhound.github.calllog import CallLog
from pinhound.github.client import ApiError, Client

Handler = Callable[[httpx.Request], httpx.Response]


def make_client(handler: Handler, waits: list[float]) -> Client:
    return Client(
        transport=httpx.MockTransport(handler),
        sleep=waits.append,
        now=lambda: 1000.0,
        log=CallLog(now=lambda: 1000.0),
    )


def test_client_has_no_write_methods() -> None:
    for name in ("post", "put", "patch", "delete", "request", "send"):
        assert not hasattr(Client, name)


def test_get_returns_json() -> None:
    client = make_client(lambda r: httpx.Response(200, json={"ok": True}), [])
    assert client.get("/repos/a/b").json() == {"ok": True}


def test_no_auth_header_without_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    make_client(handler, []).get("/x")
    assert "Authorization" not in seen[0].headers


def test_5xx_is_retried_with_backoff() -> None:
    codes = iter([502, 502, 200])
    waits: list[float] = []
    client = make_client(lambda r: httpx.Response(next(codes)), waits)
    assert client.get("/x").status_code == 200
    assert waits == [1, 2]


def test_gives_up_after_three_tries() -> None:
    client = make_client(lambda r: httpx.Response(503), [])
    with pytest.raises(ApiError, match="503 after 3 tries"):
        client.get("/x")


def test_plain_403_is_not_retried() -> None:
    waits: list[float] = []
    client = make_client(lambda r: httpx.Response(403), waits)
    assert client.get("/x").status_code == 403
    assert waits == []


def test_rate_limit_waits_until_reset() -> None:
    responses = iter(
        [
            httpx.Response(
                403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1010"}
            ),
            httpx.Response(200),
        ]
    )
    waits: list[float] = []
    client = make_client(lambda r: next(responses), waits)
    client.get("/x")
    assert waits == [11]


def test_etag_turns_into_a_conditional_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("If-None-Match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, json={"n": 1}, headers={"ETag": '"v1"'})

    client = make_client(handler, [])
    client.get("/x")
    assert client.get("/x").json() == {"n": 1}
    assert seen[1].headers["If-None-Match"] == '"v1"'


def test_every_try_is_logged() -> None:
    codes = iter([502, 200])
    client = make_client(
        lambda r: httpx.Response(next(codes), headers={"X-RateLimit-Remaining": "59"}), []
    )
    client.get("/repos/a/b")
    assert client.log.lines == [
        "1970-01-01T00:16:40Z GET /repos/a/b 502 59",
        "1970-01-01T00:16:40Z GET /repos/a/b 200 59",
    ]
