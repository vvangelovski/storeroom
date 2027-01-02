# Qualification and release evidence

Tests runs on every push and PR. Qualification runs on PRs and pushes to main. Review both workflows
at the exact head SHA before merging. No workflow publishes packages or starts
the Hetzner endurance run.

- Tests runs lint, the widget simulation, six standalone environments, optional
  integrations, PostgreSQL, RustFS and disposable MinIO. The server log names
  each test so skipped service cases are visible.
- Qualification builds both distributions, installs each in an empty environment,
  checks assets and tutorials, runs a cold SQLite restore and the contract drill.
  Playwright drives a failed upload, multi-file resume, restore and comparison
  in Chromium, Firefox and WebKit. Axe checks both screens. Manual assistive
  technology testing and production recovery rehearsals remain separate gates.
- Performance runs Mondays at 04:17 UTC and on manual dispatch. It retains
  Maintenance and Procurement samples, dependencies and PostgreSQL profiles for
  30 days. The same runner compares the original M95 commit with the current
  checkout using the [median budget](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/README.md). Recheck
  failures on controlled hardware before changing thresholds. This job does
  not certify production latency.

## Live provider qualification

Only manual dispatch on main enters the provider workflow. Require protected
environments named storeroom-aws, storeroom-hetzner, storeroom-azure,
storeroom-gcs or storeroom-r2. Require independent reviewers, restrict to
main and isolate secrets per provider. AWS and Google have separate
OIDC jobs with job-only token permission. Neither accepts stored keys.
Leave scope review unset until independent authorization. See [the setup and cleanup guide](providers.md)
for variable names and approval strings. Keep the write checkbox off until
inspection and a second approval. The optional R2 adapter uses R2_ACCOUNT,
TRIAL_ACCESS_KEY and TRIAL_SECRET_KEY with ordinary digest verification and
manual cleanup. See [verified live runs](providers.md#live-results) for the
separate AWS and Google results. Workflow validation alone does not test a bucket.
