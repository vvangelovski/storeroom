# Suspected issues for independent review

Rank reflects impact and confidence in the trigger. All examples use the [offline runner](README.md). Select the named Witnesses method for each. Check the actual assertions in cases.py before interpreting a pass. No vendor failure is claimed.

## 1. Native completion replay returns a different object's version

**Higher confidence in local behavior.** Run `test_native_receipt`. Complete one native part on the synthetic S3 alias and publish. Promote to a second S3-shaped alias whose version IDs start with copy-. Retry complete on the original token. Before promotion the result is 1. Afterwards it is copy-1 even though the original object still has version 1. Content and revision count remain correct. The lost completion response in the full test also recovers before the move.

In storeroom/native.py complete returns the mutable primary version for a terminal session. A client treating this as a receipt for its upload could use the wrong object identity. Review whether replay should confirm the original identity or explicitly refuse after placement changes. Contrast `test_signing_shape_and_direct_replay`, where direct.adopt with the original explicit version raises Conflict after promotion. The desired terminal contract remains open.

## 2. A contradictory pinned response can defeat the collection guard

**High impact under an intentionally broken provider.** Run `test_azure_identity`. Publish one staged part, store a second equal copy, damage the first version in the fixture, and ask for the first. The exact reader rejects collection. The injected downloader instead returns version 2 bytes with properties.version_id explicitly set to 2. The independent identity assertion detects the discrepancy. Azure.read requests version 1 but accepts the stream. Audit reports verified and collection removes the part. Restoring exact reads leaves the primary unreadable. The alternate bytes still exist. This is loss of staging redundancy, not proof of total loss.

See storeroom/versions.py Azure.read and storeroom/maintenance.py collect. Contrast `test_s3_identity_control`, where a contradictory VersionId is rejected. SDK availability and the shape and reliability of returned Azure properties are unverified. Review that assumption before considering any enforcement.

## 3. A contradictory generation can cause unnecessary automatic repair

Run `test_gcs_repair`. With a good primary and good backup, report generation 2 for a request for 1 on both checks. GCS.read maps the contradictory response to MissingObject. workers.reconcile reports missing and repaired and switches to backup. Removing the fault reveals the original generation still verifies. A timeout instead propagates and preserves placement. No bytes are lost. Review whether contradictory identity should abort the operation as an unreliable response. The GCS reply was fabricated. No real service behavior is inferred.

## 4. A renamed replica can disappear from operator inventory after SQL failure

Run `test_replica_receipt`. A successful local filesystem copy followed by a failed Replica insert leaves a canonical orphan. Reusing the same generated name forces Django to return a suffixed key for the second save. Repeat the insert cut. Both files contain the expected bytes and neither has a Replica row. Only the canonical name appears in maintenance.untracked. The source remains readable. UUID reuse is a deterministic way to trigger a rename. A backend that always renames would require just one cut.

lifecycle.replicate has no pending receipt equivalent to the primary write path. docs/maintenance.md already limits the inventory to canonical names. Classify as a recovery coverage gap pending review. Avoid interpreting absence from inventory as permission to delete.

## 5. Unpinned preview can advertise a candidate that cannot be pinned

Run `test_null_preview`. A successful save followed by null VersionId leaves writing state. Ordinary open verifies the digest and recovery.inspect_upload reports candidate. With identical metadata finalize raises ValueError. A transient head failure also blocks publication and a valid ID allows retry. No invalid revision was created. Preview checks observed bytes only under docs/recovery.md. Review diagnostic usefulness when pinning is required.

## Additional controls and deferred checks

`test_retention_and_adoption` rejects a wrong explicit version, verifies the right one after overwrite and reconciles a lost provider retention reply before withdrawal. The fake acknowledges a date without implementing physical WORM. `test_conditional_mutant` requires the simulated blind writer to fail the stale request contract. Neither result qualifies a service.

Deferred until separately authorized: verify actual adapter response fields and generation mismatch classifications against isolated SDK fixtures, clarify completion identity after a move, confirm exact server precondition and immutable retention semantics, and validate independent backup authority and inventory completeness. No timing, concurrent workloads, provider endpoints or live retention changes belong to this phase.
