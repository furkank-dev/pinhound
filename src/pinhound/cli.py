import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pinhound import __version__
from pinhound.github.api import GitHub, Inaccessible
from pinhound.github.cache import Cache, default_path
from pinhound.github.calllog import CallLog
from pinhound.github.client import ApiError, Client, token_from_env
from pinhound.model import ChainVerdict, Edge, Graph, Node, Verdict
from pinhound.parser.errors import ParseError
from pinhound.policy import chains, edge_id, worst
from pinhound.resolver import Limits, node_id, resolve
from pinhound.rules import WARNINGS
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
    chains: list[ChainVerdict]

    @property
    def verdict(self) -> Verdict:
        return worst(c.verdict for c in self.chains)


def run(
    gh: GitHub, targets: list[Target], limits: Limits, *, read_locks: bool = True
) -> tuple[list[Result], list[str]]:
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
                graph = resolve(gh, t.owner, t.repo, path, sha, limits, read_locks=read_locks)
            except (Inaccessible, ApiError, ParseError) as e:
                errors.append(str(e))
                continue
            root = node_id(t.owner, t.repo, sha, path)
            results.append(
                Result(t, sha, path, graph, scan_graph(graph, root), chains(graph, root))
            )
    return results, errors


def short(node: str) -> str:
    repo, _, rest = node.partition("@")
    sha, _, path = rest.partition(":")
    return f"{repo}@{sha[:7]}:{path}"


def where(edge: Edge) -> str:
    return f"{short(edge.src)}:{edge.line}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def print_scan(results: list[Result], log: CallLog) -> None:
    for r in results:
        print(f"{name(r.target)} ({r.sha[:7]}) {r.workflow}: {r.verdict}")
        # A finding that is the first bad edge of a chain is where fixing starts.
        weakest = Counter(c.weakest for c in r.chains if c.verdict != "safe")
        for f in r.findings:
            j = f.judgement
            n = weakest[edge_id(f.edge)]
            start = f"  (weakest link of {plural(n, 'chain')})" if n else ""
            print(f"  {j.verdict}[{j.code}]  {f.edge.raw}{start}")
            print(f"    --> {where(f.edge)}")
            if f.reason:
                print(f"    = {f.reason}")
            for w in j.warnings:
                print(f"    = {w}: {WARNINGS[w]}")
            for step in reversed(f.via):
                print(f"    via {where(step)} ({edge_state(step)})")
        if not r.findings:
            print("  no findings")
        print()

    for target, verdict in target_verdicts(results).items():
        print(f"{target}: {verdict}")
    findings = [f for r in results for f in r.findings]
    exposed = sum(f.judgement.verdict == "exposed" for f in findings)
    hidden = sum(f.blind_spot for f in findings)
    unknown = sum(f.judgement.verdict == "unknown" for f in findings)
    locked = sum(e.coverage == "covered" for r in results for e in r.graph.edges)
    cached = sum(line.split()[3] == "cache" for line in log.lines)
    print(
        f"{plural(len(results), 'workflow')}, "
        + f"{exposed} exposed ({hidden} in called repos), {unknown} unknown"
        + f", {locked} locked"
        + f" ({len(log.lines) - cached} requests, {cached} from cache)"
    )


def name(t: Target) -> str:
    return f"{t.owner}/{t.repo}@{t.ref}"


def target_verdicts(results: list[Result]) -> dict[str, Verdict]:
    """A repo is as bad as its worst workflow."""
    found: dict[str, list[Verdict]] = {}
    for r in results:
        found.setdefault(name(r.target), []).append(r.verdict)
    return {t: worst(v) for t, v in found.items()}


def tree_line(edge: Edge, node: Node) -> str:
    """One line of the graph tree: line number, the value as written and its state."""
    state = edge_state(edge)
    if edge.image is not None:
        text = f"{edge.line}: image {edge.raw}  {state}"
    elif edge.ref is not None and edge.ref.ref_type == "sha40" and edge.ref.ref:
        text = f"{edge.line}: {edge.raw.replace(edge.ref.ref, edge.ref.ref[:7])}  {state}"
    elif state == "locked" and edge.locked_sha:
        text = f"{edge.line}: {edge.raw}  locked -> {edge.locked_sha[:7]}"
        if edge.resolved_sha and edge.resolved_sha != edge.locked_sha:
            text += f" (ref now {edge.resolved_sha[:7]})"
    elif state == "moving" and edge.resolved_sha:
        text = f"{edge.line}: {edge.raw}  moving -> {edge.resolved_sha[:7]}"
    else:
        text = f"{edge.line}: {edge.raw}  {state}"
    if state == "moving" and edge.coverage:
        text += "  [" + edge.coverage.replace("_", " ") + "]"
    if node.lock in ("present", "absent", "unreadable"):
        text += f"  (lock {node.lock})"
    if edge.cycle:
        text += "  [cycle]"
    if node.status != "ok":
        text += f"  [{node.status}]"
    return text


def print_tree(graph: Graph, root: str) -> None:
    children: dict[str, list[Edge]] = {}
    for edge in graph.edges:
        children.setdefault(edge.src, []).append(edge)
    nodes = {n.id: n for n in graph.nodes}
    lock = nodes[root].lock
    print(short(root) + (f"  (lock {lock})" if lock != "n/a" else ""))
    shown = {root}

    def walk(node: str, indent: str) -> None:
        edges = children.get(node, [])
        for i, edge in enumerate(edges):
            last = i == len(edges) - 1
            again = " (see above)" if edge.dst in shown and nodes[edge.dst].kind != "image" else ""
            print(f"{indent}{'└── ' if last else '├── '}{tree_line(edge, nodes[edge.dst])}{again}")
            if edge.dst not in shown:
                shown.add(edge.dst)
                walk(edge.dst, indent + ("    " if last else "│   "))

    walk(root, "")


def finding_json(f: Hit) -> dict[str, Any]:
    out = {
        "verdict": f.judgement.verdict,
        "code": f.judgement.code,
        "warnings": list(f.judgement.warnings),
        "uses": f.edge.raw,
        "ref_type": f.edge.ref.ref_type if f.edge.ref else "image",
        "location": f"{f.edge.src}:{f.edge.line}",
        "via": [f"{e.src}:{e.line}" for e in f.via],
    }
    if f.edge.coverage:
        out["lock"] = f.edge.coverage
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
        out["verdict"] = r.verdict
        out["findings"] = [finding_json(f) for f in r.findings]
        out["chains"] = [c.model_dump(mode="json") for c in r.chains]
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
        "--ignore-locks",
        action="store_true",
        help="do not read actions.lock files, judge every ref by its SHA alone",
    )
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
        results, errors = run(
            GitHub(client, cache),
            args.targets,
            Limits(max_depth=args.max_depth),
            read_locks=not args.ignore_locks,
        )
    cache.close()

    if args.format == "json":
        doc = {
            "version": __version__,
            "results": [result_json(r, graph=args.command == "graph") for r in results],
            **({"targets": target_verdicts(results)} if args.command == "scan" else {}),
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
