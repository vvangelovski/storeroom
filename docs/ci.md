# Qualification and release evidence

Tests and Qualification run on PRs and pushes to main. Review both workflows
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
  checkout using the [median budget](../experiments/beta/README.md). Recheck
  failures on controlled hardware before changing thresholds. This job does
  not certify production latency.

## Live provider qualification

Only manual dispatch on main can enter a live job. Configure one protected
GitHub environment per sandbox. Restrict deployments to main and require
review. Keep credentials scoped to the matching environment and disposable
storage. Never supply production credentials or Ledgerroom's role.

| Environment | Variables in addition to TRIAL_BUCKET | Secrets |
|---|---|---|
| storeroom-aws | TRIAL_REGION, TRIAL_OWNER | TRIAL_ACCESS_KEY, TRIAL_SECRET_KEY, optional TRIAL_TOKEN |
| storeroom-r2 | R2_ACCOUNT | TRIAL_ACCESS_KEY, TRIAL_SECRET_KEY |
| storeroom-azure | AZURE_ACCOUNT | AZURE_SAS |
| storeroom-gcs | none | GCS_JSON (service account JSON) |

TRIAL_BUCKET is the bucket or Azure container name. Use private storage,
readable historical generations on GCS, and versioning on AWS and Azure.
AWS preflight checks expected owner, versioning, public access blocks and
default retention. R2 uses ordinary storage with digest verification.

Leave write unchecked for a configuration and object existence probe.
An existence check alone cannot establish read/write authorization.
With write checked, a synthetic object is uploaded under a unique
storeroom-trial/ prefix. The job verifies part replay, publication, tenant
isolation, migration to temporary disk and rollback. It does not change
bucket settings or delete provider data. Inspect the logged prefix even
after a failure and expire all trial versions with sandbox lifecycle rules.
Live requests can incur charges. Do not place confidential data in trial logs.
