import argparse
import sys
from pathlib import Path

from pinhound import __version__
from pinhound.github.cache import Cache, default_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pinhound")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--cache", type=Path, default=None, help="cache file")
    sub = parser.add_subparsers(dest="command")

    scan = sub.add_parser("scan", help="scan a repo's workflows")
    scan.add_argument("repo", help="owner/repo")

    cache = sub.add_parser("cache", help="show or clear the API cache")
    cache.add_argument("action", choices=["stats", "clear"])

    args = parser.parse_args(argv)

    if args.command == "scan":
        print(f"scan {args.repo}: not implemented yet")
        return 1

    if args.command == "cache":
        path = args.cache or default_path()
        db = Cache(path)
        if args.action == "clear":
            db.clear()
            print(f"cleared {path}")
        else:
            stats = db.stats()
            print(f"{path}\nfiles: {stats['files']}\nrefs: {stats['refs']}")
        db.close()
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
