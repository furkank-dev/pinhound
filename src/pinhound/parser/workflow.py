"""Find every `uses:` and container image in a workflow file."""

from ruamel.yaml.comments import CommentedMap

from pinhound.model import ImageSource
from pinhound.parser.errors import ParseError
from pinhound.parser.image import parse_image
from pinhound.parser.uses import parse_uses
from pinhound.parser.yamlfile import (
    Found,
    line_of,
    list_at,
    load,
    mapping_at,
    string_at,
)


def parse_workflow(text: str, *, file: str) -> Found:
    doc = load(text, file=file)
    if not isinstance(doc, CommentedMap):
        raise ParseError("a workflow must be a mapping", file=file)
    if "jobs" not in doc:
        raise ParseError("workflow has no jobs", file=file)

    found = Found()
    jobs = mapping_at(doc, "jobs", file=file)
    for job_id in jobs:
        job = mapping_at(jobs, job_id, file=file)

        if "uses" in job:
            found.refs.append(
                parse_uses(
                    string_at(job, "uses", file=file),
                    file=file,
                    line=line_of(job, "uses"),
                    job_level=True,
                )
            )

        if "steps" in job:
            parse_steps(job, found, file=file)

        if "container" in job:
            add_container(job, "container", "job_container", found, file=file)

        if "services" in job:
            services = mapping_at(job, "services", file=file)
            for name in services:
                add_container(services, name, "service", found, file=file)

    return found


def parse_steps(parent: CommentedMap, found: Found, *, file: str) -> None:
    """Also used for the steps of a composite action."""
    for step in list_at(parent, "steps", file=file):
        if not isinstance(step, CommentedMap):
            raise ParseError(
                "each step must be a mapping", file=file, line=line_of(parent, "steps")
            )
        if "uses" not in step:
            continue

        line = line_of(step, "uses")
        ref = parse_uses(string_at(step, "uses", file=file), file=file, line=line, job_level=False)
        found.refs.append(ref)
        # The image behind docker:// is a dependency of its own.
        if ref.kind == "docker_uses" and ref.path is not None:
            found.images.append(parse_image(ref.path, source="docker_uses", file=file, line=line))


def add_container(
    parent: CommentedMap, key: str, source: ImageSource, found: Found, *, file: str
) -> None:
    # Both `container: node:20` and `container: {image: node:20}` are allowed.
    holder, image_key = parent, key
    if isinstance(parent[key], CommentedMap):
        holder, image_key = parent[key], "image"
        if image_key not in holder:
            raise ParseError(f"{key} has no image", file=file, line=line_of(parent, key))

    raw = string_at(holder, image_key, file=file)
    found.images.append(parse_image(raw, source=source, file=file, line=line_of(holder, image_key)))
