# What does verification cost?

On this Mac, reading and verifying an 8 MiB revision in memory took 4.39 ms
at the median. The same data through FileField with explicit SHA-256 checks
took 4.13 ms. Choose the bounded byte API when the consumer already needs
all bytes. Use the snapshot API for large responses or tighter memory limits.

## Local disk with in-memory SQLite

[Raw samples](local.jsonl) record Python 3.12.9, Django 5.2.20 and
django-attachments-framework 0.1.0. Each timing cell is median / p95
milliseconds, rounded to two decimals. The checked FileField baseline
hashes a full readback after write and checks the bytes again on read.
It keeps the expected hash in memory. Storeroom persists metadata,
arbitrates publication and verifies the selected revision on every read.

| Method | 64 KiB write | 64 KiB read | 8 MiB write | 8 MiB read |
|---|---:|---:|---:|---:|
| FileField | 0.43 / 0.54 | 0.14 / 0.17 | 3.71 / 8.04 | 0.99 / 1.21 |
| Checked FileField | 0.47 / 0.57 | 0.16 / 0.18 | 7.12 / 10.57 | 4.13 / 4.65 |
| Attachment | 0.52 / 0.63 | 0.20 / 0.22 | 3.35 / 6.51 | 1.06 / 1.58 |
| Single + snapshot | 1.81 / 1.91 | 0.32 / 0.37 | 9.84 / 14.00 | 8.98 / 11.20 |
| Single + read_bytes | 1.82 / 2.08 | 0.31 / 0.34 | 9.34 / 12.12 | 4.39 / 4.71 |
| SQL parts + snapshot | 3.42 / 3.63 | 0.32 / 0.35 | 30.31 / 37.63 | 7.85 / 11.32 |

The two single rows have identical writes. Both snapshot rows share their
read implementation. Variation between them is measurement noise. The
8 MiB read_bytes path met the 5.5 ms target. The snapshot path and targets
for 64 KiB writes (1.2 ms), 64 KiB reads (0.3 ms) and 8 MiB writes (8.5 ms)
remain open. FileField still has the lowest overhead for plain small files.

Use the [M40 methodology](../m40/README.md). Two warmups and 30 paired
samples per size and method, randomized method order, precomputed whole
digest, one process, warm caches and an exact byte comparison after timing.
Outbox, quota checks and scanning are off. Snapshot rows include reading
the snapshot back into application memory. Memory limits differ by API.

## Query and allocation profile

[Before](before.jsonl) and [after](after.jsonl) use the same profile script
on bb5f0be and the candidate. New-document publication used 18 SQL statements
including transaction control, down from 20. An ordinary save now skips a
redundant rename update, and a newly created document skips a replay query.
A verified snapshot still uses one query and one storage open. For an 8 MiB
file read in 64 KiB blocks the traced Python peak fell from 1,338,713 to
148,694 bytes by starting large snapshots directly on disk. This separate
single-trial profile includes instrumentation. It excludes native buffers,
filesystem cache and the content returned by read_bytes.

## Emulated versioned S3

[Raw Moto samples](moto.jsonl) use two 8 MiB parts, two warmups and ten
measured rounds per method. Columns give median milliseconds from the
start of the operation. Each round uses a fresh key and checks the pinned
version with a full SHA-256 read. Storeroom includes SQL reservation, status
listing, versioning check, authorization and publication. Boto3 sends serial
parts. Django-storages chooses its own managed transfer and looks up the
version. No network latency, cloud credentials or billed requests are involved.

| Method | Stored and pinned | Including verified readback |
|---|---:|---:|
| boto3 | 113.05 | 123.94 |
| django-storages | 113.98 | 124.36 |
| Storeroom native | 131.40 | 142.85 |

This measures local emulator overhead. It cannot establish AWS throughput
or the 90% of boto3 target. The PostgreSQL harness runs in the disposable
server job. No PostgreSQL or live S3 figures are claimed. No measurements
are available for django-filer, django-cleanup or django-versatileimagefield.
These timings do not evaluate image derivatives, file browsers or automatic
deletion. The checked FileField baseline is a small custom implementation,
not a production versioning system.

## Reproduction

From the checkout in a fresh Python 3.12 environment with 3 GiB free, run

```sh
python -m pip install '.[attachments,s3]' Django==5.2.20 'moto[s3]==5.2.7' boto3==1.45.9 django-storages==1.14.6
python -c 'from experiments.m40.bench import run; run(extended=True)' > trial.jsonl
python -m experiments.m70.s3 > object-store.jsonl
python -m experiments.m70.profile_io
```

Run the profile without optional dependencies for the closest match.
For the server matrix install psycopg with its binary extra and run
`sh servers.sh` on a machine with Podman. The PostgreSQL runner creates
and drops a uniquely named disposable test database inside that cluster.

## Optional AWS trial

Use only an independent disposable versioned bucket with no default lock
rule, all four public access blocks, and lifecycle expiration for versions
and abandoned multipart uploads. Give the trial role access only to the
storeroom-trial/ prefix and read-only bucket configuration. The runner
neither provisions a bucket nor changes its configuration. Replace the
three shell variables from your own test account.

```sh
python -m experiments.m70.aws --owner "$ACCOUNT" --region "$REGION" --bucket "$BUCKET"
```

This invocation only checks the expected owner, versioning, default lock
rule and public access blocks. Review the bucket, account and lifecycle
rules independently. Adding --write smoke uploads three synthetic objects
(48 MiB total) and reads them back. Adding --write benchmark instead runs
12 rounds (576 MiB written, plus readback). Storage, requests and transfer
can incur charges. Objects are intentionally left to the sandbox lifecycle.
Never use Ledgerroom's restricted OIDC role for this experiment.
