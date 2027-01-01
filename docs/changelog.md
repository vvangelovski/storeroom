# Changes and migration

## 0.1.0b2 · public beta

[Install from PyPI](https://pypi.org/project/django-storeroom/0.1.0b2/) or review the [tagged source](https://github.com/vvangelovski/storeroom/releases/tag/v0.1.0b2). Both the wheel and source distribution passed clean installation checks with and without Django.

| Area | What you can evaluate |
| --- | --- |
| Python and Django | Local revision history, private uploads, retries and recovery. Start with a private directory controlled by one application. |
| S3 compatibility | Local MinIO exercises. They do not establish compatibility with a specific cloud account. |
| AWS S3 and Google Cloud Storage | Experimental. Offline fixtures exercise identity, inventory and cleanup checks. Live qualification is pending. |
| Azure, Hetzner Object Storage and R2 | Experimental. No live qualification for this candidate. |

Keep a separate backup. The [recovery drills](disaster-recovery.md) cover interrupted processes. Power loss, sustained load and cloud recovery need separate verification.

### What changed

* Local stores reject unsafe links and conflicting bundle states. A revision load verifies each shared payload once within the tenant and transaction. A later load verifies it again.
* Try [competing edits](competing-edits.md), [check a saved history](check-history.md) or [measure a workload](measure-history.md) before adopting a storage layout.
* The [offline provider exercise](provider-rehearsal.md) covers interrupted uploads and unexpected inventory changes.

* **Installation change.** The base distribution provides a standard-library revision API. Django users who relied on a transitive installation must request `django-storeroom[django]` or explicitly require Django >=5.2,<7. All existing integration extras still require Django. Import paths and the app label stay the same.
* Since the original b1 snapshot, the Django adapter shares validation with the core. Non-string upload digests now raise ValueError consistently. A Boolean cannot serve as a byte count when checking a content receipt.
* Recovery now tracks renamed objects and restore sources, checks copy receipts before reversal, and gates restored tenants on independent hold evidence. Review [recovery](recovery.md) and [receiver deduplication](production.md#outbox-and-recovery-workers) before restoring queues.

## Upgrade a Django application

1. Save the old lock and package. Rehearse on isolated copies of SQL, private storage and external stages. Pause writers and dispatch. Preserve independent hold and receiver records.
2. Install `python -m pip install "django-storeroom[django]==0.1.0b2"`, retaining required provider extras. Lock the resulting dependencies and run `python -m pip check`. Verify settings, storage aliases, permissions and command discovery.
3. In the application run `python manage.py showmigrations storeroom` and `python manage.py migrate --plan`. Earlier b1 installations may still be at 0007. Review [0008 through 0011](beta.md#upgrade-and-rollback) and follow the [0011 procedure](upgrade-0011.md) before applying migrations. The optional dependency change itself adds no migration.
4. Verify a known revision, replay one request and check event counts before reopening traffic. On failure keep workers fenced. Restore the prior lock and compatible code only if the schema and safety gates permit it. Otherwise recover a consistent backup and reconcile holds before reopening. Never discard unresolved receipts to force a downgrade.

## Checklist for future releases

- Confirm the normalized project name, owner and unused version against fresh PyPI metadata. Include prereleases and yanked files. Stop on uncertainty.
- Repeat the supported Python and Django matrix, core isolation, migration, crash, coverage, lint and strict documentation checks on the final tree.
- Review wheel and sdist contents, check metadata with Twine, record SHA-256 and exercise both tutorials in fresh installs of each artifact.
- Review the [earlier open gates](candidate.md), dependency change, server locking, browser accessibility, real storage and recovery evidence with maintainers. Record any exclusions explicitly. [External rehearsals](qualification.md) require separate authorization.
- Keep artifacts local pending release approval.

### Three testing tiers

- [ ] Every commit — require the [filesystem, fault and MinIO tests](qualification.md), verify workflow syntax and check scoped cleanup.
- [ ] Release — record separate inspections and approved AWS and Hetzner writes, version cleanup and cost review. Track Azure and GCS separately in [provider qualification](providers.md). A local pass leaves live results pending.
- [ ] Before 1.0 — archive bounded endurance, network interruption, mounted recovery and dual-provider migration results with platform, duration, failures and cleanup evidence. Keep unexecuted drills open.
