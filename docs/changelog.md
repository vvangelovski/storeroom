# Changes and migration

## 0.1.0b3 · unreleased

Try the candidate in a fresh virtual environment from the repository root.
Use Python 3.12 or newer. For standalone use, omit the Django extra.

```sh
python -m venv .venv-b3
. .venv-b3/bin/activate
python -m pip install ".[django]"
python -m pip check
python -c "from importlib.metadata import version; print(version('django-storeroom'))"
```

Expect `0.1.0b3`. The [public installation commands](index.md#install-the-public-beta) still install 0.1.0b2.

- [Rehearse a FileField import](adoption.md) with a frozen inventory. Preview now reads and hashes source files. Protect the JSON lines because they include tenant and file names. Use `--verify` to check a copy without writing again.
- [Profile local writes](profile-writes.md). Small verifications use a smaller buffer and directory assembly releases each part sooner. Invalid byte counts fail verification. Latency varies by workload.
- [Simulate provider failures](offline-providers.md). Multipart completion rejects a truncated final listing and verifies recovered object bytes after a lost acknowledgement.
- [Rehearse a restore](private-restore.md) and try the [contract, inspection and experiment examples](reference-apps.md) from the checkout.

### Live storage checks on January 2, 2027

- **[AWS S3 run #8](https://github.com/vvangelovski/storeroom/actions/runs/53265289216)** passed write, version-pinned readback and automatic cleanup. The probe now keeps `If-Match` on the read and deletes only the verified version ID. Failures report the stage and a sanitized reason.
- **[Google Cloud Storage run #6](https://github.com/vvangelovski/storeroom/actions/runs/53263089472)** passed write and generation-pinned readback. Cleanup remains manual. The operator removed the generation and verified an empty listing.

Both runs used GitHub OIDC. See [the inspection records and limits](providers.md#live-results) for the exact development commits and remaining tests.

### Upgrading from 0.1.0b2

No schema change from 0.1.0b2. Keep the prior environment and backups until you have checked a known revision. The offline provider exercises do not qualify live storage.

## 0.1.0b2 · public beta

[Install from PyPI](https://pypi.org/project/django-storeroom/0.1.0b2/) or review the [tagged source](https://github.com/vvangelovski/storeroom/releases/tag/v0.1.0b2). Both the wheel and source distribution passed clean installation checks with and without Django.

| Area | What you can evaluate |
| --- | --- |
| Python and Django | Local revision history, private uploads, retries and recovery. Start with a private directory controlled by one application. |
| S3 compatibility | Local MinIO exercises. They do not establish compatibility with a specific cloud account. |
| AWS S3 and Google Cloud Storage | Experimental. Offline fixtures exercise identity, inventory and cleanup checks. The later live checks apply to the 0.1.0b3 development probes only. |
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
