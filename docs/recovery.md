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
