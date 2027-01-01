# Operate the 0.1.0b1 candidate

> Historical release notes. See [current installation and migration](changelog.md).

Start with the [executable tutorial](getting-started.md). The [alpha public interface](alpha.md) remains available. Django is the sole required runtime dependency. Extras and experimental interfaces below are opt-in. The local candidate has open qualification gates.

## Upgrade and rollback

For 0010 to 0011 follow the [SQLite rollout and rollback runbook](upgrade-0011.md).

1. Stop publishers and workers. Snapshot the database, private media including pinned versions, configuration and any external staging root together. Rehearse restore on isolated storage. Follow [alpha upgrade instructions](alpha.md) first for earlier versions.
2. Install the candidate, run `python manage.py migrate storeroom` and check the migration plan. 0006 adds stage and locator to Part. Blank fields keep existing SQL data readable. 0007 adds Move checkpoints. 0008 adds tenant recovery clearance, 0009 adds a blank pending locator and 0010 adds a nullable restore source UUID. Migration 0011 adds PendingCopy for unresolved renamed replicas. It cannot reconstruct earlier orphan names. Before restoring queues, migrate [receiver deduplication](production.md#outbox-and-recovery-workers). Stop old workers before upgrading and keep the system isolated until the upgrade and any [restore checks](recovery.md#reopen-a-restored-database-safely) finish. Keep the same aliases and provider factories across all processes. Run a small audited publish, replay and read for each tenant policy before enabling optional features.
3. Before any downgrade preserve independent hold evidence, resolve pending locators and archive restore request identities. Reversing 0011 requires an empty PendingCopy table. Keep 0011 and investigate any unresolved receipts. Reversing 0010 through 0008 discards these identities, pending receipts and clearance. Older code bypasses the gate and primary verification during collection. Do not downgrade while these protections are needed. For downgrade stop writers, finish or cancel all external staging sessions and collect their parts, finish or roll back moves, export the checkpoint history and verify the resulting primaries. Check that the old build supports every remaining provider. Reverse dependent migrations first. Test `python manage.py migrate storeroom 0005` on a restored copy before switching back. Reversal drops checkpoints and external part pointers. Never reverse while those pointers are needed.
4. For disaster recovery restore the cold snapshots into new locations, fence the former writer and check aliases, encryption access, versions and permissions. Run tenant audits before allowing reads, then workers and writes. Compare quotas, holds and outbox state against the snapshot boundary. Redelivery requires idempotent consumers. The local `python -m experiments.beta.drill` exercises cold SQLite and media recovery. PostgreSQL point-in-time recovery and cloud failover still require environment-specific drills.

## Choose a transfer

For ordinary data use `api.publish` with a stable request ID, a trusted tenant and explicit expected head. A model relation also supports `Model._meta.get_field("agreement").publish(instance, file, request=rid, expected=head, authorize=policy)`. The field checks the relation's tenant. Model bulk updates bypass field hooks. Require a host policy on every untrusted path.

For atomic batches write all uploads first. Call `documents.finalize_many(tenant, tokens, authorize=policy)` outside transactions with unique IDs. Verification and scanning precede the publication transaction. Denials roll back all new heads, revisions and outbox rows. Quarantines survive failure. Underlying objects remain recoverable. Results follow caller order. Keep batches small and avoid dependent heads for the same document. For recovery see [reconcile](recovery.md).

For intermittent devices follow the [resumable protocol](maintenance.md). SQL remains the default. To keep payloads out of SQL provision an exclusive private POSIX directory on durable storage available to every worker.

```python
STOREROOM_STAGE = "parts"
STOREROOM_STAGES = {"parts": ("storeroom.stage.Directory", "/srv/private/parts")}
```

The backend factory accepts one configuration value. Its put must durably commit immutable bytes under a fresh opaque string before returning the locator. Read returns those exact bytes. Discard must tolerate missing locators. Directory uses exclusive creation, mode 0600 and file and directory fsync. The SQL row acknowledges the part only after those operations. Assembly checks shape and full digest before storage. Final verification precedes publication. Readers receive only verified snapshots or bounded bytes.

Keep old stage mappings until all parts are collected. Collection schedules discard after transaction commit. Monitor failures. Process loss before SQL commit or during cleanup may leave unreachable files. Stop writers and collectors before using `list(storeroom.stage.orphans("parts"))` after importing the module. This reports unknown UUID files across tenants. Review against backups and open transactions. No automatic orphan deletion occurs. Never point two aliases at the same staging root. Budget for temporary assembly and final storage too.

## Enable the browser screens

Use Django templates with APP_DIRS, staticfiles, authenticated sessions, CSRF middleware, a private media store and HTTPS. Collect static files and mount `path("desk/", include("storeroom.ui"))`. Configure [tenant and read policies](https://github.com/vvangelovski/storeroom/blob/main/README.md) plus two host callables.

* STOREROOM_FILE_TARGET(request, filename) returns a trusted (document key, expected head) tuple or None. Resolve an authorized job from server state. Keep its expected head stable for retries. Treat the filename as untrusted display metadata. Assign distinct targets to distinct files. A new job with the same name, hash, actor and expected head replays the same request for that document.
* STOREROOM_CAN_RESTORE(request, revision) must return True explicitly. Check current permission to create a revision and restore that source. Read authorization is checked separately. Restoration appends a copy, preserving the original and its holds. Review retention and destination policy for the new copy.

Open /desk/files/ to select multiple files. The widget hashes one file at a time in browser memory with WebCrypto. STOREROOM_MAX_BYTES defaults to 10 MiB. Configure proxy body limits and per-user throttling. On interruption select the same files again. The server reports committed parts. If the digest conflicts investigate the reservation before restarting. /desk/history/42/ shows permitted revisions among the latest 100 for document PK 42. Comparison uses recorded SHA-256 values without rendering private content. Use audit to detect actual storage damage. The API also supports `api.restore(revision, expected=head, request=rid, authorize=policy)` after source authorization.

For DRF install the rest extra. Use `storeroom.contrib.rest.Publication(data=request.data, context={"tenant": tenant, "key": key, "authorize": policy})` in an authenticated multipart endpoint outside ATOMIC_REQUESTS. Accept file, request_id and expected. Call is_valid(raise_exception=True) and save(). Return serializer.data. Scope IDs to the actor in the host, enforce upload limits, and check authentication, throttling and CSRF there.

## Move a legacy FileField

For a model with a tenant column, run the preview first. Freeze source updates and retain the original files.

```sh
python manage.py storeroom_import contracts.Contract legacy --tenant north
python manage.py storeroom_import contracts.Contract legacy --tenant north --apply
```

Output maps each nonempty file to app.model:field:pk. Reserve this namespace exclusively. Apply publishes revision 1 and rereads a verified snapshot for its digest. Rerunning after interruption revalidates successful rows. A changed source conflicts. Investigate failed writes with reconciliation before retrying. Compare the output with the source inventory and digests before connecting your DocumentField. Revert references to the original column if needed. The command leaves the source untouched and does not change application rows. For other tenant layouts use [api.import_file](application.md).

## Move between aliases

Use distinct stable trusted aliases. Stop competing moves and changes to placement. One batch identifies one frozen set of visible published revisions. Preview first.

```sh
python manage.py storeroom_move plan --tenant north --batch april --source default --destination backup
python manage.py storeroom_move plan --tenant north --batch april --source default --destination backup --apply
python manage.py storeroom_move advance --tenant north --batch april --apply
python manage.py storeroom_move inspect --tenant north --batch april
python manage.py storeroom_move rollback --tenant north --batch april --apply
```

Use the last command only to undo the batch. Restart advance to resume at a revision boundary. Copy verification precedes cutover. Inspect verifies primary identity and the copied replica when available. Run maintenance audit for all retained copies. Active provider locks block replacement. A changed primary stops the operation. The original alias, key and version stay available for verified rollback. Document and upload IDs, holds and retention remain on their rows. A crash during copy can leave an additional replica or an untracked object. Inventory and investigate without deleting. A reverted batch is terminal. Plan a fresh batch for later changes.

## Provider qualification

A Django Storage alias must save private bytes faithfully, return the actual key, and support exists and binary open. Each optional version factory receives that storage instance. Configure STOREROOM_PROVIDERS as a mapping from alias to factory or dotted path. `versions.validate(alias)` checks the callable set. A provider must offer latest(name) returning a nonempty immutable version string and read(name, version) returning a context-managed binary stream pinned to that version. Reject missing or mismatched versions. Report transport faults separately. Presign and inclusive range_read are optional. Retention and protect must be offered together. Capability inspection cannot prove server behavior.

| Backend | Configuration and offline scope |
|---|---|
| AWS S3 | s3 extra, versioning enabled, storeroom.versions.S3. Native sessions, ranges and retention require separate service checks. |
| MinIO | s3 extra, operator endpoint and region, path addressing where required. Use storeroom.versions.Compatible only after versioning and exact reads are confirmed. It deliberately omits native, signing and retention. |
| Cloudflare R2 | s3 extra, account endpoint and configured region. Leave provider and versioned alias unset for ordinary Django Storage. Use verified SQL or disk resume. No pinned adoption, native upload or compliance claim. |
| Azure Blob | azure extra, django-storages AzureStorage, storeroom.versions.Azure, blob versioning required. |
| Google Cloud Storage | gcs extra, GoogleCloudStorage with gzip disabled, storeroom.versions.GCS. Keep historical generations accessible. |

In a configured disposable Django shell import qualify from experiments.beta.qualify. Run `qualify("trial", "backup", expected=set())` for the basic R2 profile or use `expected={"latest", "read"}` for the limited versioned profiles. The default checks the declaration only. With separate write authorization in that sandbox, pass write=True to exercise part replay, publication, tenant isolation, verified cutover and exact rollback. Supply the complete declared set for full AWS S3. Keep the returned inventory for manual cleanup. On failure inspect the trial tenant records and sandbox inventory. The probe preserves all trial data.

For every future live qualification use a dedicated disposable private sandbox with least privilege. Verify tenant separation, interruption after part one, resumed manifest, exact read after overwrite, missing objects, transient errors, replica promotion and rollback. Record endpoint class, SDK versions, sizes, latency samples and remaining objects. For unsupported capabilities require explicit failure. Never enable irreversible policies as a test.

The AWS harness `python -m experiments.m70.aws --owner OWNER --region REGION --bucket BUCKET` performs live read-only preflight. Only a separately authorized run may add --write smoke or --write benchmark. It checks bucket ownership, versioning, public access controls and default retention. Capture cleanup_candidate lines. For reviewed entries call experiments.m70.aws.remove_version with client, bucket, owner, run UUID hex, key and version. Preview is default. Apply targets one confirmed version. Reconcile interrupted runs manually against the isolated sandbox, including unfinished multipart sessions. Never sweep a prefix or delete a current object by key alone.

## Reliability and gates

Use `python -m examples.maintenance` and `python -m examples.procurement` from the checkout for synthetic workflows. Procurement treats the input as already signed. It provides no signature verification. Run Hypothesis with the optional test dependency installed. See [measurements and limitations](https://github.com/vvangelovski/storeroom/blob/main/experiments/beta/README.md).

The endurance harness is **prepared only**. Never schedule automatically. After Fuzzweave has finished and an operator has authorized a separate run, review experiments/beta/endurance.py. Both --after-fuzzweave and --allow-24h are required. It uses disposable local SQLite, one 4 KiB revision per minute, a 512 MiB address space cap, 1,800 CPU seconds and a 128 MiB storage guard. Capture stdout and monitor externally. Stop on drift or resource pressure. It cannot certify cloud leaks or high-load stability.

## Retrying a historical restore

Use the same source revision, request ID, author and expected head after an
ambiguous response. A new restore uses the source's current storage. Replay
uses the original destination even after promotion. Source bytes and current
permissions are still required. A different source with identical bytes or
reuse as a normal publication conflicts. Pre-0010 rows lack source identity.
Ordinary publication replay remains supported. For a legacy restore request,
inspect the existing revision and business record before deciding on a new
request. The library cannot safely infer which source was intended.
