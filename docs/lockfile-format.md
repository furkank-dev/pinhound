# Lockfile format (gh actions-lock)

Written from the lockfile that `gh actions-lock` v0.4.1 generated for this repo. The lockfile format version is `v0.0.3`.

## Path and format

Each repo has one lockfile: `.github/workflows/actions.lock`. It is YAML. The first three lines are a comment saying not to edit it by hand, then come three keys: `version`, `workflows` and `dependencies`.

```yaml
version: 'v0.0.3'
workflows:
    '.github/workflows/ci.yml':
        - 'actions/checkout@v7.0.1'
        - 'astral-sh/setup-uv@v10.4.0'
dependencies:
    'actions/checkout@v7.0.1':
        ref: 'v7.0.1'
        commit: 'sha1-3d3c42e5aac5ba805825da76410c181273ba90b1'
        owner_id: 44036562
        repo_id: 197814629
    'astral-sh/setup-uv@v10.4.0':
        ref: 'v10.4.0'
        commit: 'sha1-1db35dd8eee11c5894872e0b383ae6c406cf738d'
        owner_id: 115962839
        repo_id: 846733598
```

## Fields

`workflows` maps each workflow file, by its path from the repo root, to the list of `owner/repo@ref` values that file uses directly.

Each key under `dependencies` is `owner/repo@ref`, with the ref exactly as written in the workflow. The fields are:

| Field | Example | Meaning |
|---|---|---|
| `ref` | `v7.0.1` | The tag or branch written in the workflow |
| `commit` | `sha1-3d3c…` | The locked commit. It starts with the hash algorithm, which Pinhound has to strip when reading. |
| `owner_id` | `44036562` | The owner's numeric GitHub id |
| `repo_id` | `197814629` | The repo's numeric id |

I have not confirmed why `owner_id` and `repo_id` are stored. My guess is that they identify the repo even after a rename.

## Observations

When `gh actions-lock` runs in fix mode, it turns the SHA in the `uses:` line into the tag (it writes `@v7.0.1` instead of `@3d3c… # v7.0.1`). The SHA stays only in the lockfile.

The lockfile is keyed by the ref written in the workflow, so leaving a SHA in the line stops GitHub from starting the workflow. The first CI run in this repo ended with `startup_failure` (run 46274092093) and this error: `Invalid lockfile: ... The lockfile is missing actions/checkout@3d3c42e5…`. For the same files, `--no-fix`, `--verify` and `--verify-local` all said "valid" and exited with 0. So in v0.4.1 the local check and the runner's check do not agree. When Pinhound says "a lockfile exists and is valid", it should follow the runner's rule, not the tool's.

The tool also works in a folder that is not a git repo and only holds `.github/`. `--no-fix` worked both with and without `GH_ACTIONS_LOCK_REPO_ROOT`. A lockfile generated from scratch with `GH_ACTIONS_LOCK_REPO_ROOT` matched the one in this repo. So a fix in a temporary folder does not seem to need `git init`.

In plain text, `--verify` only prints warnings and the line "All 1 workflow valid". With `--json` it gives `valid`, `findings` (each with `category`, `severity`, `dependency`, `remediation`) and `workflows[].dependencies[]` (`nwo`, `ref`, `sha`, `hash_algo`, `direct`). The `sha` field in the JSON has no `sha1-` prefix.

## Transitive entries

To see them, a lockfile was generated with `gh actions-lock` v0.4.1 in a scratch folder for a workflow that uses a composite action, `re-actors/cache-python-deps@release/v1`, which itself uses `actions/cache@v6`:

```yaml
workflows:
    '.github/workflows/ci.yml':
        - 're-actors/cache-python-deps@release/v1'
dependencies:
    'actions/cache@v6':
        ref: 'v6'
        commit: 'sha1-55cc8345863c7cc4c66a329aec7e433d2d1c52a9'
        owner_id: 44036562
        repo_id: 215566462
    're-actors/cache-python-deps@release/v1':
        ref: 'release/v1'
        commit: 'sha1-cb5e4347cdcefa232fd1cc80cd4a0865d9d100da'
        owner_id: 46427759
        repo_id: 933805177
        uses:
            - 'actions/cache@v6'
```

The action called from inside the composite action gets its own entry under `dependencies`, and the composite action's entry lists it under `uses`. `workflows` only lists what the workflow file uses directly.

## Reusable workflow calls

Reusable workflow calls are not in the lockfile at all. The same scratch workflow had a job with `uses: furkank-dev/ag-rt-callee/.github/workflows/reusable.yml@main`, and the generated lockfile has no trace of it, neither under `workflows` nor under `dependencies`.

The same shows up in a real lockfile. `furkank-dev/ag-rt-t-b` has one workflow whose only job calls `furkank-dev/ag-rt-t-d/.github/workflows/d.yml@main`, and its lockfile says:

```yaml
workflows:
    '.github/workflows/b.yml': []
```

So a lockfile pins the actions a repo uses, but a reusable workflow it calls stays a moving ref unless the line itself has a full SHA. What runs inside that reusable workflow is only covered by the callee repo's own lockfile, if it has one. `furkank-dev/ag-rt-callee` does: its lockfile pins `furkank-dev/ag-rt-inner@main`, the action its reusable workflow uses.

## How pinhound reads it

`src/pinhound/lockfile/reader.py` is the only code that knows this format. It was checked against the JSON schemas in [github/actions-lockfile](https://github.com/github/actions-lockfile), which also hold the format's own parser.

- Versions `v0.0.2` and `v0.0.3` are read. They differ only in the optional `hostname` field. `v0.0.1` keyed entries another way and is not read.
- A key is `owner/repo@ref`. Owner and repo are compared without case, the ref with case, as the runner does. A sub-action path is not part of the key: `actions/cache/save@v4` is looked up as `actions/cache@v4`.
- `commit` must be `sha1-` and 40 hex characters. The prefix is dropped when reading.
- An entry with a `hostname` other than `github.com` is skipped, since only github.com repos are scanned.
- A file with an unknown version, an unknown field, a missing required field or a key that is not `owner/repo@ref` is not used at all. Using part of a file could call a moving ref locked when it is not, so the ref is judged by its SHA alone instead.

A dependency counts as covered when its key is in `dependencies`. The `workflows` lists are read but not used for that yet: the runner's error message names only the missing dependency key, and whether it also checks the per-workflow list is still to be tested.
