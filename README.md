<img src="icon.svg" width="80" height="80" alt="Storeroom logo">

# Storeroom

[![PyPI version](https://img.shields.io/pypi/v/django-storeroom.svg?include_prereleases)](https://pypi.org/project/django-storeroom/) [![Read the Docs](https://readthedocs.org/projects/storeroom/badge/?version=latest)](https://storeroom.readthedocs.io/en/latest/)

Versioned documents in Python, with optional durable uploads for Django.

**Development version 0.1.0b3** is available from this checkout. [Review the changes and try the candidate](docs/changelog.md). The published beta remains 0.1.0b2.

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

Start with disposable data. See the [upgrade guide](docs/changelog.md) and [GitHub release](https://github.com/vvangelovski/storeroom/releases/tag/v0.1.0b2).

## Live storage checks

On January 2, 2027, the **0.1.0b3 development probes** authenticated with GitHub OpenID Connect, wrote one small object per provider and verified the bytes by reading the exact version back.

- The **[AWS S3](https://github.com/vvangelovski/storeroom/actions/runs/53265289216)** probe automatically deleted the tested version and confirmed an empty inventory.
- The **[Google Cloud Storage](https://github.com/vvangelovski/storeroom/actions/runs/53263089472)** probe verified the readback. An operator then removed the tested generation and confirmed that no live or noncurrent objects remained.

These checks cover the test buckets only. See [the evidence and limits](docs/providers.md#live-results) before planning a migration.

## Get started

[Recover signed terms, field photos or an experiment](docs/reference-apps.md) (checkout only)

[Try a five-minute note and rehearse a Django import](docs/adoption.md) (checkout only)

[Measure a local Django upload](docs/profile-writes.md) (checkout only)

[Recover an upload offline](docs/offline-providers.md) (checkout only)

[Rehearse a private restore](docs/private-restore.md) (checkout only)

[Start with a note in Python](docs/standalone.md) · [Save a note on disk](docs/local-note.md) · [Core API](docs/core.md) · [Full documentation](https://storeroom.readthedocs.io/en/latest/)

[Browser uploads, history, provider migration and qualification](docs/beta.md) · [Changes, migration and release gates](docs/changelog.md)

[Run the getting-started tutorial](docs/getting-started.md) · [Operations and integration guide](docs/operations.md)

[Django fields, forms, imports and async access](docs/application.md) · [Native multipart, quotas, scanning and workers](docs/production.md)

[Direct uploads, metadata, ranges and storage retention](docs/transfers.md)

[Resumable uploads and disaster recovery](docs/maintenance.md) · [Local benchmark and raw samples](experiments/m70/README.md) · [Beta upgrade and runbooks](docs/beta.md) · [Local qualification](experiments/beta/README.md)

Use a single write for ordinary files. Choose resumable staging when clients need to retry individual parts and you can budget for temporary SQL or filesystem storage. For direct browser-to-S3 transfers, use the versioned PUT flow.

Run `python -m examples.contracts` from the checkout for a disposable two-tenant recovery drill. It signs and corrects a contract, attaches evidence, recovers a damaged primary and delivers publication events.

## Recover an interrupted upload

Use `python manage.py storeroom reconcile --tenant north --older-than 900`
to preview pending uploads. [Inspect, verify and recover one upload](docs/recovery.md)
with a fresh authorization check. Reconciliation preserves stored content. The separate maintenance command can expire sessions and collect temporary SQL parts.

## Protected downloads

Mount the optional view in your project URL configuration with
`path("documents/", include("storeroom.urls"))`. Enable Django authentication
middleware and configure two callables (or dotted paths) in settings.

```python
STOREROOM_TENANT = "myapp.access.current_tenant"
STOREROOM_CAN_DOWNLOAD = "myapp.access.can_download"
STOREROOM_DOWNLOAD_SECONDS = 300
```

The tenant resolver takes a request and returns the current tenant identifier
from trusted membership context. The policy takes (request, revision) and must
return True explicitly. Check current membership and permission for that exact
document and historical revision. Missing policies deny access.

From an authenticated view, call
`storeroom.downloads.download_url(request, "agreement-42", 1)`.
Issuance raises PermissionDenied for inaccessible revisions. GET and HEAD
recheck the user, tenant, token age and policy before opening private storage.
Links remain reusable by that user until expiry or loss of permission.
The response serves verified bytes as an attachment with private, no-store
caching. Denied, missing and mismatched files return 404. Do not publish
the underlying media directory or bucket. Keep URLs out of logs and do
not cache responses upstream. The lower-level Python API still trusts its caller.

## Try a signed revision

Before reopening restored SQL, follow the [independent hold reconciliation procedure](docs/recovery.md#reopen-a-restored-database-safely). Review [upgrade and rollback](docs/beta.md#upgrade-and-rollback) before changing versions.

After installing the Django extra, add `"storeroom"` to INSTALLED_APPS and run `python manage.py migrate`. Use a private default storage. In a disposable Django shell:

```python
from hashlib import sha256
from django.core.files.base import ContentFile
from storeroom import documents

data = b"signed agreement"
intent = documents.reserve(
    tenant="north",
    key="agreement-42",
    request="sign-42",
    expected=0,
    digest=sha256(data).hexdigest(),
    size=len(data),
)
if intent.state == "reserved":
    documents.write("north", intent.pk, ContentFile(data))

# The demo checks a scope only. Supply your own current actor and business policy.
revision = documents.finalize(
    "north",
    intent.pk,
    authorize=lambda doc, upload: doc.tenant == "north" and doc.key == "agreement-42",
)
with documents.open_revision("north", "agreement-42", revision.number) as snapshot:
    assert snapshot.read() == data
```

Pin the revision number with the tenant and key for later reads. The next writer uses expected=1 and a new request identifier. A stale publisher gets Conflict. An identical request returns the original intent. Request IDs are scoped to a tenant and document.

## Failure and access boundaries

- This is a trusted server API using the default database. Authorize every action in the caller, including access to source attachments and old versions. Derive tenant from trusted context. Keep objects private. Require upload size limits and validate content separately.
- Reserve and write in autocommit outside ATOMIC_REQUESTS. After an uncertain write, retry finalize on the same token. It checks the stored bytes and authorization again. A missing or changed object raises Unverified. Storage failures may propagate. Never blindly retry writes. Once the writer has stopped, cancel an unusable intent with documents.cancel(tenant, token) and reserve a new request.
- Finalize may join the business transaction. Only its outer commit publishes the revision. Recheck business prerequisites in authorize, including whether the operation is still wanted. Returning anything except True denies publication. Cancelled and superseded pending uploads cannot publish.
- Reads verify SHA-256 and length in 64 KiB chunks before exposing a temporary snapshot. Data above 1 MiB spills to disk. Allow temporary capacity and account for backend buffering. A digest checks against database metadata. It cannot prevent tampering or recover deleted bytes.
- Choose a stable storage alias with storage= on reserve. For S3 install `django-storeroom[s3]==0.1.0b2`. Use private, exclusive keys. Returned storage renames are recorded if acknowledged. A crash before a rename is recorded can orphan an object. Cancellation and stale writes leave bytes for manual review. Withdrawal respects holds and retention dates. Physical purge remains manual. See [version recovery](docs/operations.md).
- Optional `.[attachments]` supports documents.import_attachment(tenant, token, attachment) instead of write. It copies an authorized completed source to independent storage. Finalize separately.

## Tests

Run `python -m django test tests --settings=tests.settings` for SQLite (single writer). For disposable PostgreSQL 16 with local disk and RustFS, install `python -m pip install '.[s3,attachments]' 'psycopg[binary]>=3.2'` and run `sh servers.sh` with Podman. The server suite races publishers and exits a child immediately after storage saves the file, before acknowledgment.

## M1 comparison

[Experiment, setup and results](experiments/m1/README.md) · We tested FileField, django-attachments-framework and two staged upload variants on local disk and RustFS via django-storages. All four retrieved the signed revision after a correction. Only the staged variants retained enough business metadata to recover automatically after rollback and detect changed bytes.
