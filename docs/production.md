# Operating Storeroom

These features are opt-in. Start with [the application guide](application.md)
and [recovery runbook](maintenance.md). Use a private, exclusive storage
namespace. The application owns permissions, scheduling and admission limits.

## Native S3 multipart

Install the s3 extra. Set STOREROOM_VERSIONED_ALIASES to a list containing
your django-storages S3 alias. Use a dedicated versioned bucket, no gzip and
a principal allowed to read bucket versioning, write objects, list and abort
multipart parts and read exact object versions. Configure provider cleanup of
incomplete uploads. The adapter passes content type at creation. Configure
required encryption and access defaults on the bucket. It does not import
arbitrary django-storages upload parameters or grant browser upload URLs.

```python
from storeroom import documents, native

scope = (tenant, intent.pk)  # reserved with the whole size and SHA-256
native.begin(*scope, authorize=allowed)
received = {n for n, size, etag in native.status(*scope, authorize=allowed)}
for number, part in enumerate(split_file(source, native.CHUNK), 1):
    if number not in received:
        native.put(*scope, number, part, authorize=allowed)
native.complete(*scope, authorize=allowed)
revision = documents.finalize(*scope, authorize=allowed)
```

Here split_file is your bounded source reader. Use the identical source on
resume. Native parts are **one-based**, exactly 8 MiB except the final part,
with at most 10,000 parts. Route empty files through ordinary writes. The
[SQL path](maintenance.md) uses zero-based 4 MiB immutable parts. Native
retries replace the numbered part. ETags identify parts for completion and
do not prove integrity. Finalize re-reads and hashes the pinned version.

| Interruption | Response |
|---|---|
| Creation succeeded but SQL did not commit | Retry begin. Bucket lifecycle must abort the unrecorded session. |
| Client lost part acknowledgments | Inspect status and resend uncertain numbers. Stop writers before completion. |
| Completion response lost | Retry complete on the same token before changing placement. After promotion check the revision and original provider receipt instead. A missing session triggers a latest-version lookup on its exclusive key. Finalize checks all bytes. |
| Wrong whole digest | Never publish. Cancel the stored intent and start again. Review the completed object manually. |
| Abandoned native session | Call native.abort with authorization. Stop in-flight requests first and check provider inventory afterward. |

Do not mix direct URLs, SQL staging or native multipart on one intent.
Provider I/O during begin, complete and abort can hold database locks.
Set timeouts and avoid long-lived outer transactions. No S3 object lock,
bucket policy or role is provisioned by this library.

## Quotas and placement

Set STOREROOM_QUOTAS=True and provision a Quota row per limited tenant,
for example Quota.objects.update_or_create(tenant="north",
defaults={"limit": 1073741824}). Missing rows mean unlimited. Reserve locks
the quota row before testing projected logical bytes. Configure limits
before admitting writers. Use PostgreSQL for multiple writers.

policies.usage(tenant) reports bytes and counts by state, charged logical
bytes and replica records. Withdrawn, quarantined, pending and deduplicated
documents still count. Cancelled intents, replicas and staging copies do
not add to the charge. This is neither a storage bill nor a physical cap.
Monitor abandoned sessions, orphan bytes, backup copies and database growth
separately. Cancellation releases logical capacity even when bytes remain.

- policies.reuse(tenant, new_token, source_token, authorize=allowed) binds a
  matching immutable version to a fresh reservation. Both must belong to
  the same tenant and alias. Both must pass authorization. A matching digest
  alone grants no access. Finalize separately. Provider locks apply to the
  shared physical version. Never purge by a single logical reference.
- policies.Placement("hot", "cold", "archive") selects hot on reserve,
  cold after 30 days and archive after 365 days from publication. Override
  cold_after and archive_after with positive increasing timedeltas. Configure
  each alias in STORAGES. This is routing between readable backends. A provider
  tier that requires offline restoration must be restored before verification.
- Call policy.transition(tenant, token) or policies.migrate(tenant, token,
  alias) to preview. Repeat with apply=True for an explicit verified copy
  and promotion. The old primary remains a replica. Check audit and read
  the revision before considering retirement. To reverse, promote the old
  verified copy. A race or failed SQL commit can leave an extra copy.
  Provider locks block primary replacement while active.

## Scanning and quarantine

STOREROOM_SCANNER accepts a callable or dotted path. It receives a rewound,
verified binary snapshot. Only True permits new publication. False marks the
intent quarantined and raises Unverified. Exceptions or an indeterminate result
prevent publication and permit a later retry. Run scanning in an isolated
service with resource limits and a timeout. Storeroom ships no malware engine.
A rollback of an enclosing transaction can undo the quarantine flag, so keep
the scanner enabled on every writer. Existing publications are not rescanned.
Quarantine is a database state, not physical isolation. Deny public object
access. Investigate, cancel and re-upload clean content under a new request.

## Outbox and recovery workers

Set STOREROOM_OUTBOX=True on every publisher. Set STOREROOM_EVENT_HANDLER
to a synchronous callable or dotted path accepting one dict. Each new
publication creates one Event in the same transaction. The payload contains
id, type (revision.published), tenant, key, number and token. Existing revisions
are not backfilled. Use a stable deployment namespace and deduplicate by
`workers.publication_key(deployment, payload)`. This tuple contains deployment,
tenant, event type and upload token. Receivers can import the same function
from `storeroom.outbox` without initializing Django. One upload publishes at most one revision.
Keep the tuple as separate columns or encode it unambiguously. Atomically
record it with the receiver effect. Event id is a local row number that can
repeat for a different upload after SQL restore.

Follow the [SQLite cutover runbook](upgrade-0011.md) for restored queues.
With recovery settings configured, dispatch checks tenant clearance before
claiming any events. For existing consumers, backfill receiver identities from preserved original
payloads before switching. Reconcile receiver effects with independent history
before resuming dispatch after rollback. An ID-only ledger cannot disambiguate
reused numbers. Do not infer identity from the restored database or blindly
redeliver uncertain effects. Alert on inconsistent payloads for one token.
The payload shape is unchanged. An event records
history and does not grant permission to read a withdrawn document.

```sh
python manage.py storeroom_worker metrics --tenant north
python manage.py storeroom_worker dispatch --tenant north --limit 50 --apply
python manage.py storeroom_worker reconcile --tenant north --limit 50
python manage.py storeroom_worker reconcile --tenant north --limit 50 --apply
```

A cron process or queue task can call workers.dispatch(tenant, handler).
Return normally only after durable acceptance. Raise to retry. Claims last
five minutes. Failures back off exponentially up to one hour. A process exit
leaves a lease until expiry. A stale worker cannot acknowledge another lease.
Delivery is at least once and can arrive out of order. There is no automatic
dead-lettering or event deletion. Alert on retries and growing backlog.
Do not dispatch a coroutine directly.

Recovery is a separate job. workers.reconcile is a lazy iterator. Consume
the page and pass the last token as --after to advance. Restart from the
beginning on each scheduled sweep. Default mode previews. Apply can repair
multiple primaries in that page using the first verified replica. It rechecks
under lock and retains failed locations. It does not rebuild damaged replicas.
Inspect JSON actions including degraded and unrecoverable even on exit zero.
Unexpected provider failures stop the page. For individual operator approval
use the [single-token command](maintenance.md) instead.

The existing optional StoreroomMixin admin page shows tenant bytes, upload
counts, replica records and event backlog to staff with view_upload. Resolve
the tenant in storeroom_tenant(request). workers.metrics(tenant) exposes
the same data without an admin dependency. Counts are operational snapshots.
