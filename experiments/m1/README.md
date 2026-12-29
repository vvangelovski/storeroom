# Storeroom M1 comparative trial

Use Django Storage and django-storages for S3. Keep the lifecycle logic small enough to wrap a FileField or an existing attachment. Both staged approaches recovered the intended fourth revision after rollback and refused altered bytes. Version pinning alone worked in every configuration. There is no evidence here for building an uploader or a new S3 client.

## Repeat

Use Python 3.12 with uv and running Podman. The pinned RustFS image is for arm64. On amd64 use digest sha256:731e5da6197ab36a70be97a3fc094e9b56958c2f6ec2c1386189c5817f28b249 in run.sh. Run without Python optimisation so assertions are enabled.

```sh
uv venv --python 3.12
. .venv/bin/activate
uv pip install -r requirements.txt
sh run.sh
```

Each interpreter uses isolated SQLite, synthetic bytes and a fresh filesystem directory or disposable versioned RustFS bucket. The S3 branch uses django-storages for object I/O. Only bucket setup uses the underlying client. The script removes the container on exit. See results.txt for captured output.

## Design and results

Each approach gets the same application-supplied tenant filter, unique logical revision and pinned primary key. The simulated notification records a digest of the actual bytes read for revision 2 after revision 3 exists. No provider is contacted. The fourth upload writes bytes, then raises inside the transaction before commit. A separate test replaces the signed bytes at the same key with equal-length data.

| Approach | State after rollback on either backend | Read after replacement |
| --- | --- | --- |
| One FileField per revision | Orphan | Changed bytes |
| Attachment model API | Pending attachment without revision link | Changed bytes |
| Staged FileField | Pending revision recovered twice without duplication | Blocked |
| Staged Attachment | Same recovery and active attachment | Blocked |

The staged cases persist the expected digest, key and business identity before the failing transaction. They also keep missing and mismatched pending files unavailable. Baselines omit application digest checks by design. These are properties of the integrations tested. The framework model methods bypass the HTTP and Vue flows. This trial does not compare vendor security or throughput.

## M2 decision

Test a standalone Django lifecycle service with a thin optional attachment adapter. Require a committed reservation before sending bytes. Recheck business authorization and expected revision before publication. Never publish a cancelled operation just because its bytes survived. Test an outer rollback, kill a worker, race two finalizers on PostgreSQL, and retry a lost upload acknowledgment. Use bounded streaming verification and account for storage renames, object versions and deletion. This tiny trial reads entire payloads, uses sequential retries and trusts database metadata. It does not prove concurrent safety, authorization, physical immutability or real message delivery.
