# Usage

pinhound reads workflows straight from the GitHub API. Nothing is cloned and it only sends GET requests.

```
pinhound scan TARGET...     report refs that are not pinned to a full SHA
pinhound graph TARGET...    show what each workflow calls, all the way down
pinhound cache stats|clear  look at or empty the API cache
pinhound --version
pinhound --help             also works after a command: pinhound scan --help
```

While working from a checkout, put `uv run` in front: `uv run pinhound scan ...`.

## Targets

A target is a repo or a single workflow file, with an optional ref after `@`:

```
owner/repo                                  every workflow in .github/workflows, default branch
owner/repo@v2                               same, at a tag, branch or commit
owner/repo/.github/workflows/ci.yml         only this file
owner/repo/.github/workflows/ci.yml@main    only this file, at main
```

Without `@ref` the default branch is used. You can pass more than one target.

## scan

```console
$ pinhound scan furkank-dev/ag-rt-caller
furkank-dev/ag-rt-caller@HEAD (2fd8231) .github/workflows/ci.yml
  hidden-unpinned  furkank-dev/ag-rt-inner@main
    --> furkank-dev/ag-rt-callee@a01c0df:.github/workflows/reusable.yml:14
    via furkank-dev/ag-rt-caller@2fd8231:.github/workflows/ci.yml:9 (pinned)

1 workflow, 0 unpinned, 1 hidden-unpinned (6 requests, 0 from cache)
```

Each finding shows the `uses:` value, the file and line where it is written (`-->`), and how your workflow got there (`via`, nearest call first). Locations look like `owner/repo@sha:path:line`.

There are two rules:

- `unpinned`: a ref in your own workflow is not a full 40 character SHA. Tags, branches and short SHAs all count, since any of them can be moved to point at other code.
- `hidden-unpinned`: the same thing, but inside a workflow or action you call. You can't see it in your own files, and pinning your call to a SHA does not stop it from moving.

Local `./path` actions and `docker://` images are not followed yet.

## graph

```console
$ pinhound graph furkank-dev/ag-rt-caller
furkank-dev/ag-rt-caller@2fd8231:.github/workflows/ci.yml
└── 9: furkank-dev/ag-rt-callee/.github/workflows/reusable.yml@a01c0df  pinned
    └── 14: furkank-dev/ag-rt-inner@main  moving -> a1d9456
```

The number before each line is the line of the `uses:` in its parent file. `moving -> a1d9456` is the commit the ref points to right now. A node that already showed up earlier in the tree is marked `(see above)` and not expanded again.

## Options

These work with `scan` and `graph`:

| Option | |
|---|---|
| `--format plain\|json` | `plain` is for people, `json` is for scripts. With `graph`, the JSON holds every node and edge. |
| `--cache-dir DIR` | where the cache lives, default `~/.cache/pinhound` |
| `--no-cache` | use a throwaway cache for this run only |
| `--calls-log FILE` | append one line per API call: time (UTC), method, path, status, remaining rate limit |

A calls log looks like this:

```
2026-12-07T18:42:10Z GET /repos/furkank-dev/ag-rt-inner/commits/main 200 4930
2026-12-07T18:42:11Z GET /repos/furkank-dev/ag-rt-inner/commits/main cache -
```

## Token

Public repos work without a token, but GitHub then allows only 60 requests an hour. A token raises that to 5000. pinhound reads it from `GH_TOKEN`:

```
export GH_TOKEN=github_pat_...
```

A fine-grained token with "Public repositories (read-only)" access is enough. There is no command line flag for it on purpose, so it does not end up in your shell history.

## Cache

File contents at a commit never change, so they are kept forever. A branch or tag lookup is kept for an hour. Running the same scan twice in a row sends no requests the second time:

```
1 workflow, 0 unpinned, 1 hidden-unpinned (0 requests, 6 from cache)
```

```console
$ pinhound cache stats
/home/you/.cache/pinhound/cache.sqlite
files: 4
refs: 2
$ pinhound cache clear
```

## Exit codes

Same as ruff and most linters:

| Code | Meaning |
|---|---|
| 0 | nothing found (`graph` always returns 0 unless something failed) |
| 1 | `scan` found at least one unpinned ref |
| 2 | bad arguments, or a repo, ref or file could not be read |

## Development

```
uv sync                      install everything
uv run pytest                tests, with coverage
uv run mypy                  type check
uv run ruff check            lint
uv run ruff format           format
uv run pre-commit run        everything pre-commit runs, on staged files
uv run python -m pinhound.model > schema/report.schema.json   regenerate the report schema
```

Tests don't touch the network. The API answers they need are recorded in `tests/cassettes/`. To record a cassette again, delete it and run `PINHOUND_RECORD=1 uv run pytest`.
