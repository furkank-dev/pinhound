from pathlib import Path

import pytest
from pydantic import ValidationError

from pinhound.model import Ref, Report, report_schema

SCHEMA_FILE = Path(__file__).parents[2] / "schema" / "report.schema.json"


def make_ref() -> Ref:
    return Ref(
        raw="actions/checkout@v4",
        kind="action",
        owner="actions",
        repo="checkout",
        ref="v4",
        ref_type="symbolic",
        file=".github/workflows/ci.yml",
        line=12,
    )


def test_schema_file_is_up_to_date() -> None:
    # If this fails, run: uv run python -m pinhound.model > schema/report.schema.json
    assert SCHEMA_FILE.read_text(encoding="utf-8") == report_schema()


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Ref(raw="a/b@v1", kind="action", file="x.yml", line=1, sha="abc")  # type: ignore[call-arg]


def test_models_cannot_be_changed_after_creation() -> None:
    ref = make_ref()
    with pytest.raises(ValidationError):
        ref.line = 13


def test_report_survives_a_json_round_trip() -> None:
    report = Report(tool_version="0.0.1", generated_at="2026-12-07T00:00:00Z", target="a/b")
    assert Report.model_validate_json(report.model_dump_json()) == report
