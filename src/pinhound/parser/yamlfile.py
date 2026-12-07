"""YAML helpers shared by the workflow and action parsers."""

from dataclasses import dataclass, field
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import MarkedYAMLError, YAMLError

from pinhound.model import ImageRef, Ref
from pinhound.parser.errors import ParseError


@dataclass
class Found:
    refs: list[Ref] = field(default_factory=list)
    images: list[ImageRef] = field(default_factory=list)


def load(text: str, *, file: str) -> Any:
    # Round-trip mode keeps line numbers and rejects duplicate keys.
    yaml = YAML(typ="rt")
    try:
        return yaml.load(text)
    except MarkedYAMLError as e:
        line = e.problem_mark.line + 1 if e.problem_mark else None
        raise ParseError(f"invalid YAML: {e.problem}", file=file, line=line) from e
    except YAMLError as e:
        raise ParseError(f"invalid YAML: {e}", file=file) from e


def line_of(mapping: CommentedMap, key: str) -> int:
    # The key's line: a value written on the next line should still point at `uses:`.
    line: int = mapping.lc.key(key)[0]
    return line + 1


def mapping_at(parent: CommentedMap, key: str, *, file: str) -> CommentedMap:
    value = parent[key]
    if not isinstance(value, CommentedMap):
        raise ParseError(f"{key} must be a mapping", file=file, line=line_of(parent, key))
    return value


def list_at(parent: CommentedMap, key: str, *, file: str) -> CommentedSeq:
    value = parent[key]
    if not isinstance(value, CommentedSeq):
        raise ParseError(f"{key} must be a list", file=file, line=line_of(parent, key))
    return value


def string_at(parent: CommentedMap, key: str, *, file: str) -> str:
    value = parent[key]
    if not isinstance(value, str):
        raise ParseError(f"{key} must be a string", file=file, line=line_of(parent, key))
    return value
