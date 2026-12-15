import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pinhound import __version__
from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.cache import Cache, default_path
from pinhound.github.calllog import CallLog
from pinhound.github.client import ApiError, Client, token_from_env
from pinhound.model import Edge, Graph
from pinhound.parser.errors import ParseError
from pinhound.resolver import Limits, node_id, resolve
from pinhound.scan import Hit, edge_state, scan_graph

# Same meaning as in ruff and most linters.
EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2


@dataclass
class Target:
    owner: str
    repo: str
    path: str | None
    ref: str


def parse_target(text: str) -> Target:
    value, _, ref = text.partition("@")
    parts = value.split("/", 2)
    if len(parts) < 2 or not parts[0] or not parts[1] or (len(parts) == 3 and not parts[2]):
        raise argparse.ArgumentTypeError(f"expected owner/repo[/path][@ref], got {text!r}")
    # HEAD is whatever the default branch points to.
    return Target(parts[0], parts[1], parts[2] if len(parts) == 3 else None, ref or "HEAD")


@dataclass
class Result:
    target: Target
    sha: str
    workflow: str
    graph: Graph
    findings: list[Hit]


def run(gh: GitHub, targets: list[Target], limits: Limits) -> tuple[list[Result], list[str]]:
    results, errors = [], []
    for t in targets:
        try:
            sha = gh.resolve_ref(t.owner, t.repo, t.ref)
            workflows = [t.path] if t.path else gh.list_workflows(t.owner, t.repo, sha)
        except (Inaccessible, ApiError) as e:
            errors.append(str(e))
            continue
        if not workflows:
            errors.append(f"{t.owner}/{t.repo}@{t.ref}: no workflow files")
        for path in workflows:
            try:
                graph = resolve(gh, t.owner, t.repo, path, sha, limits)
            except (Inaccessible, ApiError, ParseError) as e:
                errors.append(str(e))
                continue
            root = node_id(t.owner, t.repo, sha, path)
            results.append(Result(t, sha, path, graph, scan_graph(graph, root)))
    return results, errors


def short(node: str) -> str:
    repo, _, rest = node.partition("@")
    sha, _, path = rest.partition(":")
    return f"{repo}@{sha[:7]}:{path}"


def where(edge: Edge) -> str:
    return f"{short(edge.src)}:{edge.ref.line}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def print_scan(results: list[Result], log: CallLog) -> None:
    for r in results:
        print(f"{r.target.owner}/{r.target.repo}@{r.target.ref} ({r.sha[:7]}) {r.workflow}")
        for f in r.findings:
            print(f"  {f.rule:16} {f.edge.ref.raw}")
            print(f"    --> {where(f.edge)}")
            if f.reason:
                print(f"    = {f.reason}")
            for step in reversed(f.via):
                print(f"    via {where(step)} ({edge_state(step)})")
        if not r.findings:
            print("  no unpinned refs")
        print()

    counts = {rule: 0 for rule in ("unpinned", "hidden-unpinned", "unknown")}
    for r in results:
        for f in r.findings:
            counts[f.rule] += 1
    cached = sum(line.split()[3] == "cache" for line in log.lines)
    print(
        f"{plural(len(results), 'workflow')}, "
        + ", ".join(f"{n} {rule}" for rule, n in counts.items())
        + f" ({len(log.lines) - cached} requests, {cached} from cache)"
    )


def print_tree(graph: Graph, root: str) -> None:
    children: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        children.setdefault(edge.src, []).append(edge)
    nodes = {n.id: n for n in graph.nodes}
    print(short(root))
    shown = {root}

    def walk(node: str, indent: str) -> None:
        edges = children.get(node, [])
        for i, edge in enumerate(edges):
            last = i == len(edges) - 1
            pinned = edge_state(edge) == "pinned"
            uses = (
                edge.ref.raw.replace(edge.ref.ref or "", (edge.ref.ref or "")[:7])
                if pinned
                else edge.ref.raw
            )
            label = "pinned" if pinned else f"moving -> {(edge.resolved_sha or '')[:7]}"
            again = " (see above)" if edge.dst in shown else ""
            if edge.cycle:
                again += "  [cycle]"
            if nodes[edge.dst].status != "ok":
                again += f"  [{nodes[edge.dst].status}]"
            print(f"{indent}{'└── ' if last else '├── '}{edge.ref.line}: {uses}  {label}{again}")
            if edge.dst not in shown:
                shown.add(edge.dst)
                walk(edge.dst, indent + ("    " if last else "│   "))

    walk(root, "")


def finding_json(f: Hit) -> dict[str, Any]:
    out = {
        "rule": f.rule,
        "uses": f.edge.ref.raw,
        "ref_type": f.edge.ref.ref_type,
        "location": f"{f.edge.src}:{f.edge.ref.line}",
        "via": [f"{e.src}:{e.ref.line}" for e in f.via],
    }
    if f.reason:
        out["reason"] = f.reason
    return out


def result_json(r: Result, *, graph: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "repo": f"{r.target.owner}/{r.target.repo}",
        "ref": r.target.ref,
        "sha": r.sha,
        "workflow": r.workflow,
    }
    if graph:
        out["graph"] = r.graph.model_dump(mode="json")
    else:
        out["findings"] = [finding_json(f) for f in r.findings]
    return out


def positive_int(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"expected a whole number above 0, got {text!r}")
    return int(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pinhound",
        description="Find unpinned refs hiding behind pinned GitHub Actions workflows.",
        epilog="Set GH_TOKEN for a higher API rate limit. Public repos work without it.",
    )
    parser.add_argument("--version", action="version", version=f"pinhound {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "targets",
        nargs="+",
        type=parse_target,
        metavar="TARGET",
        help="owner/repo[@ref] for all workflows, or owner/repo/path/to/workflow.yml[@ref]",
    )
    common.add_argument("--format", choices=["plain", "json"], default="plain")
    common.add_argument("--cache-dir", type=Path, help="where to keep the API cache")
    common.add_argument("--no-cache", action="store_true", help="do not read or write the cache")
    common.add_argument("--calls-log", type=Path, help="append every API call to this file")
    common.add_argument(
        "--max-depth",
        type=positive_int,
        default=Limits.max_depth,
        metavar="N",
        help=f"stop following uses: N levels below the workflow (default {Limits.max_depth})",
    )

    sub.add_parser(
        "scan",
        parents=[common],
        help="report refs that are not pinned to a full SHA",
        description="Follow every uses: from the target's workflows and report moving refs.",
    )
    sub.add_parser(
        "graph",
        parents=[common],
        help="show the dependency tree",
        description="Show what each workflow calls, all the way down.",
    )

    cache = sub.add_parser("cache", help="show or clear the API cache")
    cache.add_argument("action", choices=["stats", "clear"])
    cache.add_argument("--cache-dir", type=Path, help="where the API cache is kept")
    return parser


def cache_file(cache_dir: Path | None) -> Path:
    return cache_dir / "cache.sqlite" if cache_dir else default_path()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "cache":
        path = cache_file(args.cache_dir)
        db = Cache(path)
        if args.action == "clear":
            db.clear()
            print(f"cleared {path}")
        else:
            stats = db.stats()
            print(f"{path}\nfiles: {stats['files']}\nrefs: {stats['refs']}")
        db.close()
        return EXIT_OK

    if args.command not in ("scan", "graph"):
        parser.print_help()
        return EXIT_OK

    log = CallLog(args.calls_log)
    cache = Cache() if args.no_cache else Cache(cache_file(args.cache_dir))
    with Client(token_from_env(), log=log) as client:
        results, errors = run(GitHub(client, cache), args.targets, Limits(max_depth=args.max_depth))
    cache.close()

    if args.format == "json":
        doc = {
            "version": __version__,
            "results": [result_json(r, graph=args.command == "graph") for r in results],
            "errors": errors,
        }
        print(json.dumps(doc, indent=2))
    elif args.command == "graph":
        for r in results:
            print_tree(r.graph, node_id(r.target.owner, r.target.repo, r.sha, r.workflow))
            print()
    else:
        print_scan(results, log)

    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if errors:
        return EXIT_ERROR
    if args.command == "scan" and any(r.findings for r in results):
        return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
