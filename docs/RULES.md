# Rules

## Requests to GitHub

The analysis client only sends GET. A test checks this.

Writes go through a separate client. If `PINHOUND_ALLOWED_OWNERS` is empty, writing is off. A request to an owner not on the list is refused before it is sent.

`fix` runs as a dry run by default and only writes a plan and a `.patch` file. Opening a PR needs `--apply`, and that only works on repos of allowed owners (our own test repos). On real repos we only do dry runs and never open a PR.

We never open an issue, PR or comment on someone else's repo. The only exception is the responsible disclosure below, and that goes through a private channel.

The `ag-rt-*` repos are evidence from the early experiments, so they are never changed and are only read at fixed commits. New experiments use the `ag-lab-*` repos.

## Secrets

A token is never written to a file. It comes from `gh auth token` or an environment variable. gitleaks runs in pre-commit and in CI.

Run logs and screenshots go through a secret scan before they are published.

## Data

Repo names in the prevalence data are anonymized with HMAC. The salt is not kept in the repo.

Raw scan data stays on the advisor's server with limited access. Only anonymous, aggregated data leaves it.

## Responsible disclosure

Two cases count as critical:

1. The account or organization that owns an inner dependency no longer exists, so someone else could take the name (repo-jacking).
2. A popular repo has an A4/A5 finding in a release or deploy workflow, and that workflow can read secrets.

If we find one of these, we report it through the channel in the repo's `SECURITY.md` or through GitHub's private vulnerability reporting. We note the date and wait 90 days. After that we only share aggregated, anonymous information.

The records are kept in `docs/aciklama-gunlugu.md`. That file stays on the server and never goes into the repo. Repo names are never given in public channels such as issues, PRs or social media.
