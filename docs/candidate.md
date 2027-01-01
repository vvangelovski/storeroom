# 0.1.0b1 local release gates

> Historical release notes. See [current installation and migration](changelog.md).

The base is main 161c8fbce2be0f1edc3dba105e7f8642ea8c6e37. No publication is automated. MIT, Python 3.12+, Django >=5.2,<7. Read the [upgrade and rollback runbook](beta.md) before testing.

## Local verification

* [Standalone checks](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/evidence/checks.txt) ran on Python 3.12.16 and 3.14.11, each with Django 5.2.20, 6.0.11 and 6.1.4. Each discovered 91 tests and skipped 25 optional or server tests. Migration checks and three disposable examples passed.
* Feature environment on Python 3.13.18 and Django 5.2.20 included DRF, Hypothesis, attachments, S3 with Moto, Azure and Google dependencies. [SQLite](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/evidence/sqlite.txt) passed 80 and skipped 11. [PostgreSQL 17](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/evidence/postgres.txt) passed 86 and skipped 5. [Combined statement coverage](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/evidence/coverage.txt) reached 1,637 of 1,714 statements, 95.5%. Optional Rooms bridges used test doubles. The UI tests cover Django responses and a Node 24 simulated DOM and transport with real WebCrypto.
* [Raw measurements](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/README.md) include six timed samples per local method. Write and resumable targets remain open. Verified read met its goal.

## Before public release

Require clean wheel and source installs, a clean migration plan, installed tutorial, packaged static assets and templates, downstream application review and a production-like restore rehearsal. Require a real browser keyboard and screen-reader review. Repeat the performance suite on controlled hardware and resolve or explicitly accept the two missed goals. Resolve the five RustFS skips, qualify the actual AWS, R2, MinIO, Azure and GCS configurations in authorized sandboxes and review cleanup manifests. Run the separate opt-in endurance gate only when permitted. No live service, endurance, signature verification or cloud disaster recovery result is claimed here.

See [CI and manual provider qualification](ci.md) for the release checks.
