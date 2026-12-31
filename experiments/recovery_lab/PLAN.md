# Pre-run expectations at 1789799

Reviewed tests/test_documents, test_recovery, test_lifecycle and relevant machine, review, beta, policies and resumable coverage. Extend isolated replay, missing primary, move, collection and hold examples across boundaries. Predictions below use caller intent and durable receipts as truth. A stronger lab safety goal can exceed the documented contract.

* Publication. Only matching bytes and fresh authorized intent may publish. Before commit expect no revision or event, after commit expect exactly one even on lost reply. Missing or partial writes must fail closed. A completed save with a returned alternate key should stay attributable even if cancelled. A key never returned may require inventory.
* Recovery. A stale copy must fail revalidation. A second worker may refuse stale work but must preserve a winner and unrelated tenants. After rollback or missing backup expect detectable damage, never replacement by mismatched bytes. A restored older database cannot infer later holds or ownership without an independent ledger.
* Protection. Holds and future retention should block withdrawal. Collection may discard redundant parts but ideally preserves the last good bytes. Test both healthy and missing primary. Provider lock success followed by SQL failure should be reconciled before relying on application policy.
* Migration. A failed transactional schema change should leave the old schema and data resumable. A failed pointer commit should leave a copied checkpoint, permit restart without another copy, and allow rollback only to verified bytes.
* Sensitivity. Break local reads, attribution and duplicate accounting deliberately. Require assertion failures and matching positive controls.

One serial process at a time, temporary SQLite, private fake aliases, one tiny part or object per write, at most two tenants and a few copies per case. Fixed schedules at SQL statements, transaction commits and storage callbacks. No parallelism, live providers or physical crash claims. Replay from clean interpreters plus a persistent temporary restart fixture. No production edits.

## Follow-up before extending probes

The low-level journal does not cover callers deriving intent from mutable metadata. Compare api.publish after lost save and reservation replies and api.restore after a lost final commit reply. Predict one durable revision per request. With the same source revision, expect replay across promotion if destination intent is stable. Re-fetch the source to avoid cached ORM state. Compare with no promotion and with changed input. Bound to one source, one append and one move.

A single successful hold check does not establish correct release across repair. Compare independent hold sets through overlapping holds, release, damaged primary, lost repair reply and retry. Expect a verified survivor, stable revision and rejection of withdrawal until all protections lapse. Include a broken local public read as a sensitivity check. One tenant, two holds, one replica.

## Copied checkpoint with later damage

The restart positive control assumes that the copied bytes remain valid. With one source and one copy, replace the copy with equal-length wrong bytes after the failed cutover commit. Expect repeat advance to reject it, retain the readable source and permit rollback and a fresh batch. A retry alone may be insufficient.
