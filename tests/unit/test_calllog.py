from pathlib import Path

from pinhound.github.calllog import CallLog


def test_lines_go_to_the_file(tmp_path: Path) -> None:
    path = tmp_path / "calls.log"
    log = CallLog(path, now=lambda: 0)
    log.write("GET", "/repos/a/b/commits/main", 200, "4999")
    log.cached("/repos/a/b/commits/main")
    assert path.read_text().splitlines() == [
        "1970-01-01T00:00:00Z GET /repos/a/b/commits/main 200 4999",
        "1970-01-01T00:00:00Z GET /repos/a/b/commits/main cache -",
    ]
