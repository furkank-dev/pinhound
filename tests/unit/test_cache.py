from pathlib import Path

import pytest

from pinhound.cli import main
from pinhound.github.cache import Cache

SHA = "a01c0df8cb89664b54841f8c4deb9aa1c5c90b00"


def test_file_round_trip() -> None:
    cache = Cache()
    assert cache.get_file("o", "r", SHA, "action.yml") is None
    cache.put_file("o", "r", SHA, "action.yml", b"runs: {}")
    assert cache.get_file("O", "R", SHA, "action.yml") == b"runs: {}"


def test_ref_expires_after_ttl() -> None:
    clock = [1000.0]
    cache = Cache(ttl=3600, now=lambda: clock[0])
    cache.put_sha("o", "r", "main", SHA)
    clock[0] += 3599
    assert cache.get_sha("o", "r", "main") == SHA
    clock[0] += 2
    assert cache.get_sha("o", "r", "main") is None


def test_cli_stats_and_clear(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "cache.sqlite"
    cache = Cache(path)
    cache.put_file("o", "r", SHA, "a.yml", b"x")
    cache.close()

    args = ["--cache-dir", str(tmp_path)]
    assert main(["cache", "stats", *args]) == 0
    assert "files: 1" in capsys.readouterr().out
    main(["cache", "clear", *args])
    main(["cache", "stats", *args])
    assert "files: 0" in capsys.readouterr().out
