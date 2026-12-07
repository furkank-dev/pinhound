"""Resolver runs against real API answers recorded once with vcrpy.

To record again: delete tests/cassettes/<name>.yaml and run with PINHOUND_RECORD=1.
"""

import os
from pathlib import Path
from typing import Any

import vcr

from pinhound.github.api import GitHub
from pinhound.github.cache import Cache
from pinhound.github.client import Client, token_from_env
from pinhound.resolver import resolve

CASSETTES = Path(__file__).parent.parent / "cassettes"
# The rest (cookies, request ids, server details) is not needed to replay.
KEEP = {"content-type", "etag", "x-ratelimit-remaining", "x-ratelimit-reset"}


def keep_some_headers(response: dict[str, Any]) -> dict[str, Any]:
    response["headers"] = {k: v for k, v in response["headers"].items() if k.lower() in KEEP}
    return response


recorder = vcr.VCR(
    cassette_library_dir=str(CASSETTES),
    record_mode="once" if os.environ.get("PINHOUND_RECORD") else "none",
    filter_headers=["authorization"],
    before_record_response=keep_some_headers,
    decode_compressed_response=True,
)

CALLEE = "furkank-dev/ag-rt-callee@a01c0df8cb89664b54841f8c4deb9aa1c5c90b00"


def test_chain_of_ag_rt_caller() -> None:
    gh = GitHub(Client(token_from_env()), Cache())
    with recorder.use_cassette("ag-rt-caller.yaml"):
        graph = resolve(gh, "furkank-dev", "ag-rt-caller", ".github/workflows/ci.yml", "main")

    assert [n.kind for n in graph.nodes] == ["reusable", "workflow", "composite"]
    callee_edge, caller_edge = graph.edges
    assert caller_edge.dst == f"{CALLEE}:.github/workflows/reusable.yml"
    assert caller_edge.ref.ref_type == "sha40"
    # The callee is pinned, but inside it the action still moves with main.
    assert callee_edge.ref.raw == "furkank-dev/ag-rt-inner@main"
    assert callee_edge.ref.ref_type == "symbolic"

    # A second run with the same cache sends no request at all.
    gh.client.log.lines.clear()
    with recorder.use_cassette("ag-rt-caller.yaml"):
        again = resolve(gh, "furkank-dev", "ag-rt-caller", ".github/workflows/ci.yml", "main")
    assert again == graph
    assert all(line.split()[3] == "cache" for line in gh.client.log.lines)


def test_cassettes_hold_no_credentials() -> None:
    for cassette in CASSETTES.glob("*.yaml"):
        text = cassette.read_text().lower()
        for word in ("authorization", "github_pat_", "ghp_", "gho_", "cookie", "email"):
            assert word not in text, f"{word} in {cassette.name}"
