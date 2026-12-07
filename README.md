# pinhound

Sniffs out unpinned refs hiding behind pinned workflows.

pinhound follows reusable workflows that are pinned to a SHA and checks what they call inside.
Early work in progress: it can follow the chain and report moving refs, lockfiles are not checked yet.

```
pinhound scan owner/repo
pinhound graph owner/repo/.github/workflows/ci.yml@main
```

See [docs/usage.md](docs/usage.md) for targets, options and exit codes.

License: MIT
