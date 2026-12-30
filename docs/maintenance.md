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
that lack upload or replica references on that alias. Storage.listdir must fit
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
