"""Turn one `uses:` value into a Ref.

The split rules come from zizmor's github-actions-models crate, src/common.rs
(MIT, see LICENSES/github-actions-models.txt). Ref types, the job/step check
and the stricter error cases are ours.
"""

import re

from pinhound.model import Ref, RefKind, RefType
from pinhound.parser.errors import ParseError

SHA40 = re.compile(r"[0-9a-fA-F]{40}")
# git prints 7 characters by default. A tag made only of hex digits also lands
# here, which is fine: both are moving refs anyway.
SHORT_SHA = re.compile(r"[0-9a-fA-F]{7,39}")
WORKFLOW_PATH = re.compile(r"\.github/workflows/[^/]+\.ya?ml")


def ref_type(ref: str) -> RefType:
    if SHA40.fullmatch(ref):
        return "sha40"
    if SHORT_SHA.fullmatch(ref):
        return "short_sha"
    return "symbolic"


def parse_uses(raw: str, *, file: str, line: int, job_level: bool) -> Ref:
    """job_level is True for `jobs.<id>.uses` and False for a step's `uses:`."""
    # GitHub drops surrounding whitespace before reading the value.
    value = raw.strip()

    def error(message: str) -> ParseError:
        return ParseError(f"{message}: {value!r}", file=file, line=line)

    if not value:
        raise error("empty uses")
    if "${{" in value:
        raise error("expressions are not allowed in uses")
    # "./x" is a folder in the job's workspace, "$/x" is the repo that holds
    # this file, at this file's commit.
    if value.startswith(("./", "$/")):
        self_repo = value.startswith("$/")
        if self_repo and "@" in value:
            raise error("$/ uses cannot have an @ref")
        local_path = value[2:]
        if not local_path:
            raise error("empty path")
        if job_level and not WORKFLOW_PATH.fullmatch(local_path):
            raise error("a local reusable workflow must be a file in .github/workflows/")
        kind: RefKind
        if self_repo:
            kind = "self_reusable" if job_level else "self_action"
        else:
            kind = "local_reusable" if job_level else "local_action"
        return Ref(raw=value, kind=kind, path=local_path, file=file, line=line)

    if value.startswith("docker://"):
        if job_level:
            raise error("a job cannot use a docker image")
        image = value.removeprefix("docker://")
        if not image:
            raise error("docker uses without an image")
        return Ref(raw=value, kind="docker_uses", path=image, file=file, line=line)

    # zizmor splits at the last @. GitHub refuses a value with two, so we do too.
    if value.count("@") != 1:
        raise error("expected exactly one @")
    target, ref = value.split("@")
    if not ref:
        raise error("missing ref after @")

    parts = target.split("/", 2)
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise error("expected owner/repo")
    owner, repo = parts[0], parts[1]
    path = parts[2] if len(parts) == 3 else None
    if path == "":
        raise error("empty path after owner/repo/")

    if job_level and (path is None or not WORKFLOW_PATH.fullmatch(path)):
        raise error("a reusable workflow must be a file in .github/workflows/")

    return Ref(
        raw=value,
        kind="reusable" if job_level else "action",
        owner=owner,
        repo=repo,
        path=path,
        ref=ref,
        ref_type=ref_type(ref),
        file=file,
        line=line,
    )
