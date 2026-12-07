"""Inputs follow zizmor's github-actions-models tests (src/common.rs, MIT)."""

import pytest

from pinhound.model import ImageRef
from pinhound.parser.errors import ParseError
from pinhound.parser.image import parse_image


def image(raw: str) -> ImageRef:
    return parse_image(raw, source="job_container", file="ci.yml", line=3)


@pytest.mark.parametrize(
    ("raw", "registry", "name", "tag", "digest"),
    [
        ("alpine", None, "alpine", None, None),
        ("alpine:3.8", None, "alpine", "3.8", None),
        ("alpine:", None, "alpine", None, None),
        ("localhost/alpine:3.8", "localhost", "alpine", "3.8", None),
        ("localhost:1337/alpine:3.8", "localhost:1337", "alpine", "3.8", None),
        ("ghcr.io/foo/alpine", "ghcr.io", "foo/alpine", None, None),
        ("library/alpine:3.8", None, "library/alpine", "3.8", None),
        ("alpine@sha256:abc", None, "alpine", None, "sha256:abc"),
        ("alpine:3.8@sha256:abc", None, "alpine", "3.8", "sha256:abc"),
    ],
)
def test_split(
    raw: str, registry: str | None, name: str, tag: str | None, digest: str | None
) -> None:
    ref = image(raw)
    assert (ref.registry, ref.name, ref.tag, ref.digest) == (registry, name, tag, digest)
    assert not ref.dynamic


def test_expression_is_kept_as_dynamic() -> None:
    ref = image("${{ matrix.image }}")
    assert ref.dynamic
    assert ref.name == "${{ matrix.image }}"


@pytest.mark.parametrize("raw", ["", "  ", ":3.8", "ghcr.io/@sha256:abc"])
def test_rejected(raw: str) -> None:
    with pytest.raises(ParseError):
        image(raw)
