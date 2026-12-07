"""Read an action's action.yml: what it runs and what it depends on."""

from dataclasses import dataclass

from ruamel.yaml.comments import CommentedMap

from pinhound.parser.errors import ParseError
from pinhound.parser.image import parse_image
from pinhound.parser.workflow import parse_steps
from pinhound.parser.yamlfile import Found, line_of, load, mapping_at, string_at


@dataclass
class Action(Found):
    using: str = ""
    # Path of the Dockerfile inside the action, read by the Dockerfile parser later.
    dockerfile: str | None = None


def parse_action(text: str, *, file: str) -> Action:
    doc = load(text, file=file)
    if not isinstance(doc, CommentedMap):
        raise ParseError("an action file must be a mapping", file=file)
    if "runs" not in doc:
        raise ParseError("action has no runs", file=file)

    runs = mapping_at(doc, "runs", file=file)
    if "using" not in runs:
        raise ParseError("runs has no using", file=file, line=line_of(doc, "runs"))
    using = string_at(runs, "using", file=file)
    action = Action(using=using)

    if using == "composite":
        if "steps" not in runs:
            raise ParseError("composite action has no steps", file=file, line=line_of(doc, "runs"))
        parse_steps(runs, action, file=file)
    elif using == "docker":
        if "image" not in runs:
            raise ParseError("docker action has no image", file=file, line=line_of(doc, "runs"))
        image = string_at(runs, "image", file=file)
        line = line_of(runs, "image")
        if image.startswith("docker://"):
            action.images.append(
                parse_image(
                    image.removeprefix("docker://"), source="action_image", file=file, line=line
                )
            )
        else:
            # Anything else is a path to a Dockerfile, usually just "Dockerfile".
            action.dockerfile = image
    elif not using.startswith("node"):
        raise ParseError(f"unknown runs.using: {using!r}", file=file, line=line_of(runs, "using"))

    return action
