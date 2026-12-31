# Resumable uploads and recovery

Start with the [executable example](getting-started.md). All APIs here run in
trusted application code. Resolve the tenant and actor on the server. Bound
request bodies, session counts and total reserved bytes per tenant before
reading data. The library supplies no public upload route or quota service.

## Choose one transfer method per reservation

| Method | Best fit | Resource cost |
|---|---|---|
| documents.write | A reliable server-side stream | One storage write, then a verification read |
| direct.put_url and adopt | Browser to versioned S3 | Single signed PUT and pinned version verification |
| multipart.put and assemble | Retryable application uploads | SQL copy, temporary disk copy, storage write and verification |

Never issue a direct PUT URL for an intent you might later assemble. An issued URL
can remain usable until expiry. Use exclusive keys and separate reservations.
SQL staging works with ordinary Django Storage. It does not call S3 UploadPart.

## Client protocol

1. Compute the full size and SHA-256 hex digest. Reserve once with a stable
   request ID. Zero bytes require no parts. Check the returned state on retry.
2. Split into 4 MiB blocks (4,194,304 bytes). Only the last may be shorter.
   Pass immutable bytes, a zero-based integer and the part's SHA-256 hex
   digest to multipart.put. The callback receives the document and upload
   and must return True. Keep it fast because mutations lock rows.
3. Call multipart.status after a disconnect. Compare the returned count and
   ordered (number, digest) pairs with the source. Send missing parts in any
   order. Identical retries return False. Conflicting bytes require cancellation
   and a fresh request ID. Status is a snapshot and lists all received parts.
4. Call multipart.assemble outside application transactions. It streams the
   parts through a temporary file, checks total size and digest, then claims
   the write. Allow one full file of temporary disk per assembly plus database
   storage, WAL, backup and backend buffering. Protect temporary data like
   originals. Do not use this route for files larger than your available budget.
5. Call documents.finalize with fresh authorization. A competing head change
   raises Conflict. Resolve the business conflict before starting another intent.

| State after disconnect | Next action |
|---|---|
| reserved or staging | Check status and resume. A missing part prevents assembly. |
| writing or stored | Run [reconciliation](recovery.md). If bytes are missing, first rule out an active writer, then cancel and reserve anew. |
| published | Reuse the revision. Repeating finalize checks permission and bytes again. |
| cancelled | Use a new request ID. Collection remains separate. |

## Bound SQL staging growth

Run previews with a trusted administrative account. Output is JSON Lines.
Replace TOKEN with one UUID. Add --apply only to the reviewed single-token
invocation. There is no automatic scheduler.

```sh
python manage.py storeroom_maintenance expire --tenant north --hours 168
python manage.py storeroom_maintenance expire --tenant north --token TOKEN --hours 168 --apply
python manage.py storeroom_maintenance collect --tenant north --hours 24
python manage.py storeroom_maintenance collect --tenant north --token TOKEN --hours 24 --apply
```

Both ages measure time since the newest accepted part. Replay and status
checks do not refresh it. Expiry cancels staging only. Collection deletes
only temporary parts for published or cancelled rows. An old session may
qualify immediately after cancellation. No additional grace period starts
at cancellation. Collection preserves the published document and its holds.
Back up SQL before cleanup if you need temporary data for investigation.

For a global, cross-tenant inventory, iterate maintenance.untracked("default")
as an operator. It lists current lowercase 32-hex keys directly under storeroom/
that lack upload, replica or pending copy references on that alias. Storage.listdir must fit
in memory. Renamed objects, hidden versions and other prefixes are outside the
scan. A concurrent copy may appear before its database record. Recheck against
backups, provider inventory and active writers. Never delete based on this list.

## Restore a damaged primary

Configure an independent private Django storage alias named backup. Call
lifecycle.replicate("north", token, "backup") after publication. Keep SQL
backups separately, including storage aliases, versions and token relationships.
A replica alone cannot reconstruct document ownership or history.

```sh
python manage.py storeroom_maintenance audit --tenant north
python manage.py storeroom_maintenance repair --tenant north --token TOKEN --replica 7
python manage.py storeroom_maintenance repair --tenant north --token TOKEN --replica 7 --apply
python manage.py storeroom_maintenance audit --tenant north --token TOKEN
```

Use the replica ID returned by audit. Audit reads every distinct referenced
copy of active published revisions. A nonzero exit signals an unhealthy copy,
an unavailable check or a missing requested row. A healthy primary with no
replicas passes, so monitor replica coverage separately. Repair locks the row
during I/O, verifies the selected copy again and changes the primary pointer.
Healthy primaries, active provider locks and unexpected transport errors block
repair. Never treat an outage as proof of data loss.

The previous primary remains a replica for investigation. Audit keeps reporting
that fault even after reads recover. Confirm the primary digest, open the exact
revision, make a new independent replica and investigate the damaged location.
No storage object is deleted. Repeat this drill in isolation after restoring SQL
and before reopening writes. Record elapsed restore time and the newest restored
revision to evaluate your own recovery objectives.

## Collection after damage or restore

Before cleanup on restored SQL follow the [hold recovery procedure](recovery.md#reopen-a-restored-database-safely).
For eligible published uploads both preview and apply stream and verify the
current primary under the upload transaction. Allow a full object read per
eligible upload and plan for lock duration. A missing, mismatched or
unreadable primary stops collection even with a good replica. Existing SQL
parts and external stage references remain available for investigation.
Repair or independently restore and verify the primary first. A preview
never authorizes a later apply. Cancelled intents need no published object.
Resolve any pending locator before collection.

Placement writers must use the same upload lock. SQLite lacks row-level
select-for-update protection, so serialize writers and maintenance. Quiesce
external changes during verification and collection. SQL cannot prevent
a provider deleting or replacing bytes after verification. Keep independent
backups. Holds protect published revisions and do not require retaining
redundant staging data. A competing repair can report a healthy-primary
conflict. Re-audit and retry from the last confirmed cursor.

## Investigate uncertain copies

After a renamed save, the library records the returned key before verifying
and registering the replica. A successful registration removes the pending
receipt in the same transaction. Stop copy workers before inspecting. In a
private Django shell, use a known upload UUID and confirmed tenant.

```python
from storeroom import maintenance

pending = list(maintenance.pending_copies("north", token))
```

Each pair is a storage alias and a private key. The receipt is evidence of a
save response only. It grants no read or promotion authority. It is excluded
from audit and repair candidates. A later successful copy leaves earlier
unresolved receipts available for investigation. Compare with provider
inventory, versions, backup state and active writers. Never delete or
promote based on a pending locator. If the receipt itself cannot be saved,
handle LocatorError privately as described in [recovery](recovery.md).
A process loss before the receipt still requires independent inventory.

A contradictory version response raises documents.VersionMismatch, a subtype
of Unverified. Audit, repair and collection stop. Investigate provider mapping,
object identity and permissions before retrying. Genuine missing objects and
content mismatches remain eligible for verified repair. The Azure adapter
checks returned version_id when the downloader supplies properties. A
stream without properties still depends on the client's pinned request
contract. Confirm this contract independently before enabling cleanup.
