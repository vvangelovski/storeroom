# Recover an upload offline

Try losing an acknowledgement after the last byte arrives. In about two
minutes you can see which retries preserve one revision and when to stop.
These exercises and the two native multipart safeguards below are in this
checkout only. Installing PyPI 0.1.0b2 alone won't give you these changes.

## Try the fault lab

Start at the root of a clean checkout with Python 3.12+, SQLite, Django
5.2 or 6.x already installed and writable private temporary space.
Use a fresh shell without project settings, service configuration or
credentials. The commands use disposable SQLite, memory and temporary
files. You don't need a cloud SDK, endpoint or account.

~~~sh
unset STOREROOM_PG STOREROOM_S3
python -m django --version
python -m django test tests.test_offline_providers --settings=tests.settings -v2
~~~

Expect 11 tests and `OK`. Injected timeouts are caught inside the tests.
Rerunning starts fresh. If Python can't find `tests` or `ci`,
return to the directory containing `pyproject.toml`. If Django is missing,
activate your Django environment. Keep the standalone core environment
separate. If any test fails, keep the traceback private and stop before
using the affected path.

## Follow one revision

* In `test_resume`, part 2 arrives first. Listing stops after one page.
  Retry listing the same session. Two three-byte parts appear. Completion
  writes version 3 and times out. SQL still says `native`. Retry completion
  with the same tenant, upload and authorization. The missing session
  triggers a head lookup. Recovery now verifies pinned bytes against size
  and digest before recording `stored`. Publication verifies again. Version
  4 arrives later but revision 1 still reads `signed`.
* In `test_truncated`, all expected parts appear but the final page still
  signals more. The checkout now rejects this listing before completing.
  A missing truncation field remains compatible with existing adapters.
  Silent truncation can escape detection if the expected manifest looks
  complete. Obtain a fresh complete listing. Never guess missing ETags.
* In `test_move`, a verified filesystem copy survives a failed promotion.
  Inspect the saved batch step, then resume that step. A second advance
  keeps the same copy. Rollback refuses a corrupted original and leaves
  the good copy serving reads. Only after the fixture restores original
  bytes does rollback return to the exact source name and version.
  Revision identity stays constant. Keep both copies.

## Choose a capability

The matrix describes advertised Python methods tested locally. It cannot
establish endpoint support, permissions, durability or compliance.

| Adapter | Version identity and reads | Additional capabilities and boundaries |
| --- | --- | --- |
| Ordinary Django storage | No version provider by default | Require exclusive names and verified bytes |
| S3 | Version ID, pinned full and range reads | Presign, retention and protection methods. Native multipart requires S3 and enabled versioning |
| Compatible | Version ID and pinned full read | No advertised range, native multipart, signing or lock support |
| GCS | Generation and pinned full read | Local probe double rejects stale create and download conditions |
| Azure | Blob version ID and pinned full read | Local storage double rejects stale ETag and conflicting lease |

GCS generation conditions in the probe and Azure write conditions in the
fixture are separate from the version reader. Neither adapter advertises
conditional writes or lease management. A failed save can leave `writing`.
Reconcile the exact object before deciding whether to finalize or cancel.
Avoid blind retries or bypassing another owner's lease.

## Decide when to stop

A matching digest proves content equality only. Require exclusive key
ownership and a trusted inventory even for identical bytes. Recovery reads
the full candidate under a database transaction, so budget for additional
I/O and lock time. On head drift, missing versions, a digest failure or
uncertain ownership, preserve all versions and session identifiers
privately. Ask the storage owner to reconcile the original receipt, tenant,
key, upload ID, versions and outstanding parts. Never clear a prefix or
abort an unknown upload. Incomplete inventory, orphan sessions and extra
versions block trial cleanup. A timed-out creation may have no SQL receipt.

See [interrupted trial recovery](provider-rehearsal.md) for additional
inventory checks. Live AWS and GCP authorization, Azure validation and
all other real provider checks remain pending. This lab grants no approval.
