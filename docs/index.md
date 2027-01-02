# Storeroom

[![PyPI version](https://img.shields.io/pypi/v/django-storeroom.svg?include_prereleases)](https://pypi.org/project/django-storeroom/) [![Read the Docs](https://readthedocs.org/projects/storeroom/badge/?version=latest)](https://storeroom.readthedocs.io/en/latest/)

Keep numbered copies of a file and recover an earlier version without losing the revisions that came after it.

**Development version 0.1.0b3** is available from this checkout. [Review the changes and try the candidate](changelog.md). The published beta remains 0.1.0b2.

## Install the public beta

Use Python 3.12 or newer in a fresh virtual environment. Choose one command.

**Standalone Python** has no runtime dependencies.

```sh
python -m pip install django-storeroom==0.1.0b2
```

**Django 5.2 or 6.x** adds recoverable uploads to your application.

```sh
python -m pip install "django-storeroom[django]==0.1.0b2"
```

Start with disposable data. See the [upgrade guide](changelog.md) and [GitHub release](https://github.com/vvangelovski/storeroom/releases/tag/v0.1.0b2).

## Live storage checks

On January 2, 2027, the **0.1.0b3 development probes** authenticated with GitHub OpenID Connect, wrote one small object per provider and verified the bytes by reading the exact version back.

- The **[AWS S3](https://github.com/vvangelovski/storeroom/actions/runs/53265289216)** probe automatically deleted the tested version and confirmed an empty inventory.
- The **[Google Cloud Storage](https://github.com/vvangelovski/storeroom/actions/runs/53263089472)** probe verified the readback. An operator then removed the tested generation and confirmed that no live or noncurrent objects remained.

These checks cover the test buckets only. See [the evidence and limits](providers.md#live-results) before planning a migration.

## Choose a tutorial

[Recover signed terms, field photos or an experiment](reference-apps.md) (checkout only)

* **I want to keep my originals.** [Try a note and rehearse an import](adoption.md) from a checkout.
* **I have bytes in Python.** [Publish, correct and restore a note](standalone.md) in memory with no runtime dependencies. The history lasts as long as you keep the returned value.
* **I want to save a note on disk.** [Reopen it from Python](local-note.md) using local files and SQLite, then [share identical bytes](deduplication.md).
* **I have an input and a result.** [Reproduce an experiment](experiment.md) with plain Python. See [bundle recovery](bundle-guide.md) and the [bundle API](bundles.md).
* **I need to explain a result.** [Trace a rainfall report](trace.md), [restrict access](trace-guide.md) or check the [lineage API](lineage.md).
* **I collect small records.** [Build a weather collection](collection.md), [check an import](collection-guide.md) or consult the [collection API](collections.md).
* **I need a second copy.** [Restore a replica](restore-replica.md), [review retained copies](replica-guide.md) or see the [replica API](replicas.md).
* **I want to practice recovery.** [Interrupt a rainfall update](drill.md), [check the results](drill-guide.md) or see the [drill API](faults.md).
* **I want to query a dataset.** [Filter a weather index](query.md) with optional DuckDB, [verify it](query-guide.md) or see the [analytics API](analytics.md).
* **I edit notes offline.** [Resume a journal edit](browser-notes.md) in Python and try the optional keyboard exercise. See [retry help](note-retry.md) and the [transfer API](note-api.md).
* **I need durable uploads.** [Create a Django application](getting-started.md) with a database and private file storage. Try retries and a legal hold in a temporary directory.
* **I already run Storeroom.** [Review the dependency change](changelog.md) before upgrading. For an interrupted upload, [preview the recorded state](recovery.md) before attempting another write.

## Where to look next

| Task | Guide |
| --- | --- |
| Check a retry across two tenants | [Check a saved history](check-history.md) |
| Resolve a stale edit | [Save two competing edits](competing-edits.md) |
| Check a backup after an interruption | [Check a restored backup](disaster-recovery.md) |
| Compare file counts and read costs | [Measure a local history](measure-history.md) |
| Investigate an interrupted provider trial | [Compare receipts offline](provider-rehearsal.md) |
| Check a build | [Test an installation](check-install.md) and [review local builds](readiness.md) |
| Check a request or verify bytes | [Core API](core.md) |
| Use fields, forms and async views | [Django integration](application.md) |
| Choose single, staged or direct transfer | [Transfers](transfers.md) and [production controls](production.md) |
| Inspect damaged storage or promote a copy | [Maintenance](maintenance.md) and [operations](operations.md) |
| Rehearse a database change | [Migration 0011](upgrade-0011.md) and [test boundaries](qualification.md) |

Examples use synthetic content. Tenant labels alone grant no access.
