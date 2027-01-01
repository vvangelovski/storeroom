# Test storage and recovery safely

## Local checks

From the checkout with the Django extra installed, run these one at a time.

```sh
python -m django test tests --settings=tests.settings
python -m tests.local_restart
python -m tests.recovery_restart
python -m tests.upgrade_0011
python -m tests.outbox_restore
```

Leave STOREROOM_PG and STOREROOM_S3 unset. The restart drill uses a new
temporary SQLite database and media directory. It exits after saving bytes,
inside a publication transaction and after commit. Expect a single revision
and event after replay, a rejected stale writer and a rejected same-length
substitution. It tests process interruption with serialized writers.
Power loss, simultaneous SQL locks and storage durability need separate tests.

## Tier 1 · every push and pull request

Use a new virtual environment from the repository root. Install
`python -m pip install '.[s3]' 'moto[s3]>=5,<6' hypothesis`.
Run the local checks above, then `python -m ci.drills smoke` and
`python -m django test tests.test_sandbox tests.test_native --settings=tests.settings`.
The smoke runs two serialized storage moves, reversals and SQLite reopens,
then a process crash drill. Expect both pass messages. Moto simulates two
versioned buckets. The RustFS session test stays skipped without its own server.

The Tests workflow also builds MinIO from a fixed revision. It injects a
connection reset after the first response byte, rejects partial content,
retries a pinned read, checks the bytes and deletes the verified trial version.
A local success does not establish real provider permissions or durability.

### Reproduce the MinIO job with rootless Podman

Use an authorized disposable Linux test environment with Podman, Git, curl,
OpenSSL, Python and the S3 extra. Check both loopback ports are unused. Use
a fresh shell without cloud profiles or proxy overrides. Keep tracing off.
The build needs public downloads and several GB of temporary space.
This is a manual recipe. CI runs the same source directly on its runner.

```sh
set -eu
set +x
scratch=$(mktemp -d)
name=storeroom-minio-$(openssl rand -hex 6)
git clone --no-checkout https://github.com/minio/minio.git "$scratch/src"
git -C "$scratch/src" checkout --detach 9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
podman run --rm -v "$scratch/src:/src:Z" -w /src docker.io/library/golang:1.25 \
  go build -p 1 -mod=readonly -o /src/minio .
export MINIO_ROOT_USER=trialadmin
MINIO_ROOT_PASSWORD=$(openssl rand -hex 24)
export MINIO_ROOT_PASSWORD
podman run -d --rm --name "$name" --log-driver=none \
  -e MINIO_ROOT_USER -e MINIO_ROOT_PASSWORD -p 127.0.0.1:9000:9000 \
  --tmpfs /data:rw,size=256m -v "$scratch/src:/src:ro,Z" \
  docker.io/library/golang:1.25 /src/minio server --address :9000 --console-address :9001 /data
trap 'podman stop "$name" >/dev/null' EXIT
curl --noproxy '*' -fsS --retry 15 --retry-connrefused http://127.0.0.1:9000/minio/health/ready
PROVIDER=minio WRITE=true TRIAL_BUCKET="$name" NO_PROXY=127.0.0.1 \
  AWS_EC2_METADATA_DISABLED=true TRIAL_ACCESS_KEY="$MINIO_ROOT_USER" \
  TRIAL_SECRET_KEY="$MINIO_ROOT_PASSWORD" python -m ci.provider
unset MINIO_ROOT_USER MINIO_ROOT_PASSWORD
```

Expect `verified-clean`, destination `disk` and `interrupted_read` true.
Exit this shell to stop the disposable container and discard its tmpfs.
Remove only the scratch checkout you created after inspection. If readiness
fails, stop and check the bind address and free space. Never substitute a
shared service. In the dedicated release checkout the supplied
`sh ../minio-local` wrapper performs the probe against an already isolated
loopback server. Do not copy its environment into the repository.

## Tier 2 · release qualification

Follow the [provider tutorials](providers.md). Every external check, including
inspection, requires manual approval. Preserve a redacted report and mark any
untested provider pending.

## Tier 3 · before 1.0

Run only on dedicated test systems after storage, time and cost approval.
Record build ID, platform, mode, cycle count, elapsed time, success messages
and inventory result. Stop on any nonzero exit, timeout, mismatch or abandoned
upload. Quarantine unexpected objects and keep the affected gate closed.

1. **Endurance.** First run the two-cycle smoke. Then use
   `APPROVE_DRILL=endurance timeout 2h python -m ci.drills endurance --cycles 1000`
   on private temporary disk. Choose a preapproved budget of 1–10,000 cycles.
   Each cycle must add one revision and reverted move and verify the bytes
   after a database reopen. Check space and memory against the agreed limits.
   This measures serial small-object work. A production load profile is separate.
2. **Interrupted network read.** Run the isolated MinIO probe above or
   `python -m django test tests.test_native.Native.test_two_versioned_sandboxes --settings=tests.settings`
   with Moto installed. Require a real pass, never a skip. The client drops a
   stream after one byte and must recover the original bytes on a fresh GET.
   No network interface or service is changed. Real transport outages are pending.
3. **Mounted disk.** Have an operator confirm a pre-existing, dedicated writable
   mount, reliable SQLite locks, free space and a private empty 0700 child
   directory owned by the runner. Substitute its absolute path below.
   `APPROVE_DRILL=mounted timeout 5m python -m ci.drills mounted --directory /mnt/trial/empty --cycles 2`.
   The command refuses ordinary directories, symlink paths and occupied targets.
   It creates its own scratch directory on the mount and runs both the reopen
   and crash checks there. Require both pass messages and an empty child after
   exit. Preserve leftovers for inspection after a timeout. No mount, remount,
   power loss or forced eviction is automated.
4. **Cross-provider move.** Use the two-bucket Moto test. The
   [live pair remains held](providers.md#aws-to-hetzner). Never mix
   provider identities in a single job.
