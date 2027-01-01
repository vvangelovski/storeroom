# M20–M45 development release

> Historical release notes. See [current installation and migration](changelog.md).

Version 0.1.0.dev2 is a local alpha candidate. The only required runtime
dependency is Django. Install S3 or attachment extras only for those integrations.

| Milestone | Delivered behavior |
|---|---|
| M20–M22 | SQL part model, bounded immutable writes and replay detection |
| M23–M25 | Resume status, verified disk assembly and acknowledgment recovery |
| M26–M28 | Staging inspection, idle cancellation and global orphan reporting |
| M29–M30 | Age-gated SQL collection and single-token apply controls |
| M31–M33 | Existing verified replication extended with distinct-copy audit, fault classification and operator reports |
| M34–M35 | Guarded replica promotion and recovery drill |
| M36–M38 | FileField, checked FileField and attachment baselines |
| M39–M40 | Single and staged measurements, paired samples and percentile analysis |
| M41–M43 | Executable tutorial, operator guide and CLI safeguards |
| M44–M45 | Ruff checks, Django matrix, packaging and release gates |

## Upgrade from dev1

Back up SQL and private media. Apply `python manage.py migrate storeroom`
before enabling new writers. Migration 0004 adds a part table with a unique
upload and number pair. Existing uploads need no backfill. Upgrade workers
and reconciliation jobs together so they understand the staging state.
Keep the feature disabled until all processes have upgraded.

To roll back, stop new multipart reservations and drain or cancel all staging
sessions. Resolve writing and stored intents and review temporary data.
Prefer leaving the additive table in place. Reversing 0004 drops every part
and cannot restore an interrupted client session.

## Before tagging an alpha

- Run `ruff check`, `ruff format --check`, and `python -m build`.
- Install the wheel in an empty environment and run `python -I ci/tutorial.py`.
- Run `python -m django makemigrations --check --dry-run --settings=tests.settings`
  and `python -m django test tests --settings=tests.settings` on Django 5.2,
  6.0 and 6.1. SQLite tests assume a single writer.
- Run the servers job with disposable PostgreSQL and RustFS. Require the
  concurrency, process-exit and version-retention tests to execute. Review any
  skips. A green SQLite run alone does not clear this gate.
- Before making AWS support claims, repeat the [transfer checks](transfers.md)
  and [recovery drill](maintenance.md) on a dedicated versioned test bucket.
  Keep irreversible lock trials out of production. Archive results separately
  from [local measurements](https://github.com/vvangelovski/storeroom/blob/main/experiments/m40/README.md).
