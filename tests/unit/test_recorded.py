"""Resolver runs against real API answers recorded once with vcrpy.

To record again: delete tests/cassettes/<name>.yaml and run with PINHOUND_RECORD=1.
"""

import json
import os
from pathlib import Path
from typing import Any

import pytest
import vcr

from pinhound.cli import main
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
INNER_LOCKED = "d5faf425208ead5b4205a904eb7d1ca576dbc7d9"


def test_chain_of_ag_rt_caller() -> None:
    gh = GitHub(Client(token_from_env()), Cache())
    with recorder.use_cassette("ag-rt-caller.yaml"):
        graph = resolve(gh, "furkank-dev", "ag-rt-caller", ".github/workflows/ci.yml", "main")

    assert [n.kind for n in graph.nodes] == ["reusable", "workflow", "composite"]
    callee_edge, caller_edge = graph.edges
    assert caller_edge.dst == f"{CALLEE}:.github/workflows/reusable.yml"
    assert caller_edge.ref is not None
    assert caller_edge.ref.ref_type == "sha40"
    # The action moves with main, but the callee's own lock pins it.
    assert callee_edge.ref is not None
    assert callee_edge.raw == "furkank-dev/ag-rt-inner@main"
    assert callee_edge.ref.ref_type == "symbolic"
    assert callee_edge.coverage == "covered"
    assert callee_edge.dst == f"furkank-dev/ag-rt-inner@{INNER_LOCKED}:action.yml"
    assert callee_edge.resolved_sha != INNER_LOCKED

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


def run_cli(
    args: list[str], capsys: pytest.CaptureFixture[str], cassette: str = "scan-ag-rt-caller.yaml"
) -> tuple[int, str]:
    with recorder.use_cassette(cassette):
        code = main([*args, "--no-cache"])
    return code, capsys.readouterr().out


def test_scan_counts_the_locked_ref(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_cli(["scan", "furkank-dev/ag-rt-caller"], capsys)
    assert code == 0
    assert "no findings" in out
    assert "1 workflow, 0 exposed (0 in called repos), 0 unknown, 1 locked" in out


def test_scan_without_locks_reports_the_hidden_ref(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_cli(
        ["scan", "furkank-dev/ag-rt-caller", "--ignore-locks"],
        capsys,
        cassette="scan-ag-rt-caller-ignore-locks.yaml",
    )
    assert code == 1
    assert "exposed[A4]  furkank-dev/ag-rt-inner@main  (weakest link of 1 chain)" in out
    assert "furkank-dev/ag-rt-caller@HEAD: exposed\n" in out
    assert "--> furkank-dev/ag-rt-callee@a01c0df:.github/workflows/reusable.yml:14" in out
    assert "= W2: lock not used, only the SHA counts" in out
    assert "1 workflow, 1 exposed (1 in called repos), 0 unknown" in out


def test_scan_json(capsys: pytest.CaptureFixture[str]) -> None:
    _, out = run_cli(["scan", "furkank-dev/ag-rt-caller", "--format", "json"], capsys)
    (result,) = json.loads(out)["results"]
    assert result["workflow"] == ".github/workflows/ci.yml"
    assert result["findings"] == []
    assert result["verdict"] == "safe"
    (chain,) = result["chains"]
    assert chain["path"][-1].endswith("reusable.yml:14")
    assert json.loads(out)["targets"] == {"furkank-dev/ag-rt-caller@HEAD": "safe"}


def test_graph_tree(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_cli(["graph", "furkank-dev/ag-rt-caller"], capsys)
    assert code == 0
    assert "  (lock present)" in out
    assert "    └── 14: furkank-dev/ag-rt-inner@main  locked -> d5faf42 (ref now " in out
