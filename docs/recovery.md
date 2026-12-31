# Recover interrupted uploads

Use an operator account with trusted database and private storage access.
These commands run outside the web download policy. Restrict shell access,
protect the output and confirm the tenant before acting.

## Inspect and preview

```sh
python manage.py storeroom inspect --tenant north
python manage.py storeroom verify --tenant north --token UUID
python manage.py storeroom reconcile --tenant north --older-than 900
```

Replace UUID with a token from inspect. All three commands emit one JSON
object per upload. Inspect reads only database metadata. Verify checks
known objects, including published revisions. Reconcile without a token
checks reserved, writing and stored rows. The optional age filter uses
seconds since reservation, not time since last activity. Stop the writer
and confirm the business operation is still wanted before recovery.

| Output | Operator action |
| --- | --- |
| not_written | A reservation has no write attempt. Resume the original upload or cancel it. |
| missing | Check the configured alias and key. An in-flight upload might be incomplete. |
| mismatch | Investigate the length or SHA-256 discrepancy before attempting recovery. |
| unavailable | Check the backend and permissions. The exception class is reported without provider details. |
| verified and stale | Another revision won. Review the intended change and reserve a new request if appropriate. |
| verified and candidate | Check current authorization and preview the exact token again. |

Missing, mismatched or unavailable objects make the command exit nonzero
after reporting the batch. A candidate only describes the observed bytes
and document head. The preview cannot authorize publication.

## Publish one reviewed candidate

Set STOREROOM_AUTHORIZE_RECOVERY to a callable or dotted path. It receives
the locked document and upload. Check current application records for the
tenant, request identity, approval and cancellation status. Return True only
for an authorized publication. Use the normal application workflow if it
must also record a business change in the same transaction.

```sh
python manage.py storeroom reconcile --tenant north --token UUID
python manage.py storeroom reconcile --tenant north --token UUID --apply
```

Apply rechecks stored content and calls the standard finalize path with
the policy. Repeating an authorized apply confirms the existing revision.
Missing policies fail closed. No command rewrites objects, scans unrelated
bucket keys, guesses renamed keys, deletes bytes or repairs a published
file. Restore damaged content from independently verified backups.

## Reopen a restored database safely

**Older SQL cannot reveal unknown later holds.** A verified audit checks
referenced content. It cannot prove policy completeness or compliance. Keep
the restored system isolated from traffic, writers, workers and cleanup.
Use the following procedure with trusted operators and USE_TZ enabled.

1. Before an incident, export the latest authoritative state from a quiesced
   source for each tenant. Preserve the exact bytes in independent private
   storage. Preserve the expected SHA-256, tenant list, checkpoint identity
   and ordering separately under trusted change control. Refresh after policy,
   publication and placement changes. Use an independent change ledger to
   account for changes since the export. An old export or a digest calculated
   solely from the restored database cannot establish freshness.

   ```python
   from hashlib import sha256
   from storeroom.protection import export_holds

   evidence = export_holds("north")
   digest = sha256(evidence).hexdigest()
   ```

2. Before opening **any** restored process, deploy the current migrations
   and configure a fresh, never reused incident ID outside SQL. Set the
   tenant pins from the independently approved latest checkpoint. For example
   in Django settings, using operator-supplied values, set
   `STOREROOM_RECOVERY_INCIDENT = incident_id` and
   `STOREROOM_HOLD_DIGESTS = {"north": trusted_digest}`.
   Keep the same configuration across restarts. A new restore requires a
   new incident even if restoring the same backup. If evidence is unavailable,
   leave the tenant out of the mapping and keep it offline. Never substitute
   a new export from the suspect database.

3. In a trusted Django shell with all other activity paused, load the preserved
   bytes. Review the proposed count before running the apply line separately.

   ```python
   from pathlib import Path
   from storeroom.protection import reconcile_holds

   evidence = Path("/private/recovery/north.json").read_bytes()
   print(reconcile_holds("north", evidence))
   ```

   ```python
   print(reconcile_holds("north", evidence, apply=True))
   print(reconcile_holds("north", evidence))  # expect zero
   ```

   A zero preview still needs apply to record clearance. Only missing active
   holds on matching visible revisions can be reinstated. Original actor,
   reference and creation time are preserved. Apply verifies the full snapshot
   again and records clearance in the same transaction. An interrupted apply
   can be repeated while quiesced. Conflicting releases, withdrawals, retention,
   placement or revision sets require investigation and an authoritative
   recovery source. Never clear a discrepancy by releasing a hold. If there is
   an error or the latest checkpoint cannot be established, **stay offline**.

4. Reconcile all tenants against the independent roster. Before dispatch,
   [check surviving receivers](production.md#outbox-and-recovery-workers) for
   event ID reuse after database rollback. Verify provider
   protections separately, run [copy audits](maintenance.md), inspect missing
   objects and untracked keys, then confirm application authorization and
   business records before reopening. Keep the incident and pins in place.
   Clearance records one completed comparison. It does not continuously
   synchronize changes. Preserve new independent evidence for future restores.

Either setting enables the gate. Missing or invalid configuration or missing
clearance blocks publication, hold release, withdrawal, promotion, collection
and outbox dispatch. Check [receiver cutover](upgrade-0011.md#migrate-receivers-before-allowing-delivery)
separately before dispatch.
Both settings absent preserves existing deployments' behavior. The library
cannot detect a database rollback automatically. The gate does not stop reads,
direct SQL, reservations, staging, provider operations or older processes.
Isolation and a fresh incident remain essential. The digest checks exact bytes.
Trust, completeness and freshness come from the independent evidence process.
The snapshot includes private locators and actors and requires memory for
one tenant's published history and holds. Run reconciliation offline.

## Recover a provider rename

A write or assembly may return a different key. Cancellation stays terminal.
If the placement update fails after the receipt is recorded, inspect reports
`pending_locator`. Stop the writer. Under the trusted operator account call
`maintenance.recover_locator("north", token)` from the storeroom maintenance
module, then repeat with `apply=True` to attach that recorded key. False means
no pending receipt. This operation never publishes or deletes anything.
Verify the object and use normal authorized recovery for writing rows.
Cancelled rows remain cancelled. Collection refuses unresolved receipts.
Check provider inventory separately for suffixes outside the global scan.

If neither metadata write can be confirmed, catch
`storeroom.documents.LocatorError` at the trusted write boundary and preserve
its token, storage and name attributes privately for manual reconciliation.
Do not expose them to clients. A process loss before the receipt, a backend
that never returns a key or a complete database outage can still require
independent provider records. Never guess ownership or delete by name.

## Interrupted versioned writes

Verification of a writing row resolves the current version on a copy of the
intent. An empty or null provider pin produces unavailable and review. Restore
version access and verify again. Inspect without verification remains SQL only.
A preview does not bind the version or reserve a publication. Keep the writer
stopped and recheck identity at apply time.
