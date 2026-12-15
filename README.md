# pinhound

Sniffs out unpinned refs hiding behind pinned workflows.

pinhound follows reusable workflows that are pinned to a SHA and checks what they call inside.
A ref counts as pinned when it is a full SHA or when the right repo's `actions.lock` records it.
Early work in progress.

```
pinhound scan owner/repo
pinhound graph owner/repo/.github/workflows/ci.yml@main
```

See [docs/usage.md](docs/usage.md) for targets, options and exit codes.

License: MIT
