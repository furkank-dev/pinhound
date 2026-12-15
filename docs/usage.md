# Usage

pinhound reads workflows straight from the GitHub API. Nothing is cloned and it only sends GET requests.

```
pinhound scan TARGET...     report refs that neither a full SHA nor a lockfile pins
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
$ pinhound scan furkank-dev/ag-rt-t-caller
furkank-dev/ag-rt-t-caller@HEAD (c103952) .github/workflows/ci.yml
  hidden-unpinned  furkank-dev/ag-rt-t-d/.github/workflows/d.yml@main
    --> furkank-dev/ag-rt-t-b@095157a:.github/workflows/b.yml:6
    = a reusable workflow call is never locked, only a full SHA pins it
    via furkank-dev/ag-rt-t-caller@c103952:.github/workflows/ci.yml:5 (pinned)
  hidden-unpinned  furkank-dev/ag-rt-inner@main
    --> furkank-dev/ag-rt-t-d@a2cd588:.github/workflows/d.yml:9
    = furkank-dev/ag-rt-t-d@a2cd588 has no actions.lock
    via furkank-dev/ag-rt-t-b@095157a:.github/workflows/b.yml:6 (moving)
    via furkank-dev/ag-rt-t-caller@c103952:.github/workflows/ci.yml:5 (pinned)

1 workflow, 0 unpinned, 2 hidden-unpinned, 0 unknown, 0 locked (11 requests, 0 from cache)
```

Each finding shows the `uses:` value, the file and line where it is written (`-->`), why no lock covers it (`=`), and how your workflow got there (`via`, nearest call first). Locations look like `owner/repo@sha:path:line`.

A ref is pinned when it is a full 40 character SHA, or when the lockfile that is in charge of it records it. Which lockfile that is depends on where the ref is written:

- In your workflow, or in an action your workflow uses: your repo's `.github/workflows/actions.lock`, at the scanned commit.
- In a reusable workflow you call from another repo, or in an action that workflow uses: that repo's lockfile, at the commit you call.
- A reusable workflow call itself is never written into any lockfile. Only a full SHA pins it.

When a lockfile covers an action, pinhound follows the action at the locked commit, since that is the one the runner checks out. A lockfile that cannot be read (an unknown format version, an unknown field) is not used at all, and the ref is judged by its SHA alone. The same happens everywhere with `--ignore-locks`.

There are three rules:

- `unpinned`: a ref in your own workflow is not pinned. Tags, branches and short SHAs all count, since any of them can be moved to point at other code. A container image counts when it has no `@sha256:` digest; images never go into a lockfile.
- `hidden-unpinned`: the same thing, but inside a workflow or action you call. You can't see it in your own files, and pinning your call to a SHA does not stop it from moving.
- `unknown`: pinhound could not check what is behind a ref. The line after `=` says why: the repo or file is gone or private, the API kept failing, the file is not valid YAML, a limit was hit (see `--max-depth`), or an image name comes from an expression. The rest of the graph is still checked.

What gets followed:

- `owner/repo@ref` actions and `owner/repo/.github/workflows/x.yml@ref` reusable workflows, and everything they use in turn.
- `$/path` is read from the same repo and commit as the file it is written in.
- `./.github/workflows/x.yml` is read from the same repo and commit as the calling file, as GitHub does.
- `./path` actions are read from your repo at the scanned commit, since that is what `actions/checkout` puts in the workspace by default. If a job checks out something else, this can be wrong.
- `container:`, `services:`, `docker://` and a Docker action's `docker://` image are shown as images. Images built from a Dockerfile are not read yet.

## graph

```console
$ pinhound graph furkank-dev/ag-rt-caller
furkank-dev/ag-rt-caller@2fd8231:.github/workflows/ci.yml  (lock absent)
└── 9: furkank-dev/ag-rt-callee/.github/workflows/reusable.yml@a01c0df  pinned  (lock present)
    └── 14: furkank-dev/ag-rt-inner@main  locked -> d5faf42 (ref now a1d9456)
```

The number before each line is the line of the `uses:` in its parent file. `locked -> d5faf42` is the commit the callee's lockfile pins, and `ref now a1d9456` shows that `main` has moved on since. A ref with no lock behind it shows `moving -> a1d9456`, the commit it points to right now, and why: `[no lock]`, `[not covered]` or `[unreadable]`. `(lock present)` after a workflow says whether its repo has a lockfile at that commit. A node that already showed up earlier in the tree is marked `(see above)` and not expanded again.

A few more marks can show up at the end of a line:

| Mark | Meaning |
|---|---|
| `[cycle]` | this call leads back to a file higher up on the same path |
| `[inaccessible]` | the repo, ref or file does not exist or is private |
| `[api_error]` | GitHub kept answering with an error, even after retries |
| `[parse_error]` | the file is not a valid workflow or action |
| `[limit]` | not read, because of `--max-depth` or because one repo used up its share of requests |

## Options

These work with `scan` and `graph`:

| Option | |
|---|---|
| `--format plain\|json` | `plain` is for people, `json` is for scripts. With `graph`, the JSON holds every node and edge. |
| `--cache-dir DIR` | where the cache lives, default `~/.cache/pinhound` |
| `--no-cache` | use a throwaway cache for this run only |
| `--calls-log FILE` | append one line per API call: time (UTC), method, path, status, remaining rate limit |
| `--ignore-locks` | do not read lockfiles; every ref that is not a full SHA counts as moving |
| `--max-depth N` | how many levels of `uses:` to follow below the workflow, default 10. The runner itself stops nesting composite actions at 10. |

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

File contents at a commit never change, so they are kept forever. So is the fact that a commit has no lockfile. A branch or tag lookup is kept for an hour. Running the same scan twice in a row sends no requests the second time:

```
1 workflow, 0 unpinned, 0 hidden-unpinned, 0 unknown, 1 locked (0 requests, 8 from cache)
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
| 1 | `scan` found at least one unpinned or unknown ref |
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
