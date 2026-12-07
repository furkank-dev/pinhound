"""Split a container image name into registry, name, tag and digest.

Registry detection comes from zizmor's github-actions-models crate,
src/common.rs (MIT, see LICENSES/github-actions-models.txt).
"""

from pinhound.model import ImageRef, ImageSource
from pinhound.parser.errors import ParseError


def is_registry(part: str) -> bool:
    # Same rule as Docker: "ubuntu" in "ubuntu/x" is a user, "ghcr.io" is a host.
    return part == "localhost" or "." in part or ":" in part


def parse_image(raw: str, *, source: ImageSource, file: str, line: int) -> ImageRef:
    value = raw.strip()
    if not value:
        raise ParseError("empty image", file=file, line=line)

    # The real name is only known when the workflow runs.
    if "${{" in value:
        return ImageRef(raw=value, name=value, source=source, dynamic=True, file=file, line=line)

    registry = None
    rest = value
    first, slash, after = value.partition("/")
    if slash and is_registry(first):
        registry, rest = first, after

    # Docker accepts both at once ("alpine:3.8@sha256:..."), zizmor keeps the
    # tag inside the name in that case.
    rest, _, digest_part = rest.partition("@")
    digest = digest_part or None
    # The registry port is already gone, so the only ":" left is the tag.
    name, _, tag_part = rest.partition(":")
    tag = tag_part or None

    if not name:
        raise ParseError(f"image without a name: {value!r}", file=file, line=line)

    return ImageRef(
        raw=value,
        registry=registry,
        name=name,
        tag=tag,
        digest=digest,
        source=source,
        file=file,
        line=line,
    )
