# Local evidence for the beta

These are short runs on a shared one-CPU Linux container with a 2 GiB limit and no swap. Other host activity was unmeasured. Use these samples for diagnosis. They cannot establish production capacity.

## PostgreSQL and warm private disk

Python 3.13.18, Django 5.2.20, PostgreSQL 17.12 on loopback with 16 MiB shared buffers, default durability. Each trial uses 8 MiB of repeated x bytes, fresh object keys and precomputed full and part hashes. Reads use read_bytes after a single verified write. Writes include reserve, persistence, full verification and publication. Resume includes two puts, assembly and publication. No scanner, quota or events. The repeated payload compresses well in PostgreSQL TOAST, so WAL will differ for real photos.

| Operation | Baseline median ms | After median ms | Goal ms |
|---|---:|---:|---:|
| Single write | 16.60 | 15.99 | <10 missed |
| Verified read | 5.14 | 5.45 | <6.5 passed |
| SQL resume | 165.08 | 164.23 | <35 missed |
| Filesystem resume | unavailable | 44.76 | <35 missed |

See [before](before.jsonl) and [after](after.jsonl). Row zero includes tracemalloc and is excluded from the six timed samples. Traced Python peaks exclude native memory, caches and already allocated inputs. In the after run the first SQL assembly path peaked at 25,204,755 bytes and disk at 8,425,882. In the final round of the initial disk profile the WAL difference was about 3 KiB versus 104 KiB for SQL. The LSN delta includes concurrent cluster activity. SQL counts use execute_wrapper and exclude driver transaction control. Backend counters cover Django open, save and exists calls. Instrumentation adds overhead. Small differences between runs are inconclusive.

Use an empty disposable unprivileged cluster on loopback with the tests.settings database and user. Install Django, psycopg[binary] and the optional attachments extra. Run from the checkout. The baseline uses the profile from bd8d7c3 against the original runtime. Keep STOREROOM_S3 unset. This writes records into the disposable postgres database and removes temporary media at process exit.

```sh
export DJANGO_SETTINGS_MODULE=tests.settings STOREROOM_PG=55439
# Set POSTGRES_PASSWORD for the disposable cluster.
PROFILE_DISK=1 python -m experiments.beta.profile > /tmp/current.jsonl
python -m experiments.beta.budget experiments/beta/after.jsonl /tmp/current.jsonl
```

For CI on a matched machine, supply STOREROOM_BUDGET_BASE to the existing server job with a reviewed baseline from that machine. The threshold is the baseline median plus the larger of 20% or 4.45 times its median absolute deviation. At least five measured samples per method are required. On failure check resource contention and repeat on an isolated runner before changing budgets. This is a relative gate. Track product goals separately.

## Corrected quotes and equipment photos

Run `python -m experiments.beta.domain` in a dedicated environment with the packages in the first [local row](domain.jsonl), libmagic, and their dependencies. Here python-magic-standalone 0.4.29 supplied libmagic. For [django-storages on Moto](domain-moto.jsonl) also install django-storages 1.14.6 with S3, boto3 1.45.11 and Moto 5.2.7. Run `python -c 'from experiments.beta.domain import main; main(emulated=True)'`. Both use SQLite in memory. The Moto run uses unversioned test storage and disables transfer threads.

One pair consists of two writes and a historical read of the first row. Randomized method order, identical input pairs, one separately traced round then six timed rounds. Times below are medians in ms on local disk. The raw rows include each latency, traced allocation peak, logical media growth before damage, and a count of writer function lines as a narrow measure of integration effort. It excludes schema, configuration, policy, retrieval and repair code. No developer hours were measured.

| Model in data | Two photos | Read photo | Two quotes | Read quote |
|---|---:|---:|---:|---:|
| Plain FileField | 0.510 | 0.191 | 0.447 | 0.191 |
| Clean, django-cleanup selected | 0.560 | 0.199 | 0.468 | 0.195 |
| Photo, versatileimagefield | 0.560 | 0.201 | — | — |
| File, django-filer | 1.673 | 0.461 | 1.574 | 0.391 |
| Attachment framework | 1.318 | 0.249 | 1.269 | 0.245 |
| Checked FileField | 1.237 | 0.258 | 0.818 | 0.212 |
| Revision, Storeroom | 8.560 | 0.456 | 7.899 | 0.402 |

Plain methods keep separate rows. Only Checked and Revision write and verify a second copy, persist digests and check the selected read. They used twice the payload storage and recovered the original in every recorded damage trial. Other methods returned the damaged bytes through the tested ordinary file interface. This says nothing about separate recovery tooling. The checked implementation uses a transaction and a unique revision constraint but lacks tenant policy, replay, retention and lifecycle management. Storeroom adds those abstractions and incurs substantial overhead. File cleanup on deletion, image derivatives, folder management, legal workflows, SQL growth and remote network latency are outside this comparison. The replica aliases share a failure domain in the fixtures.

The [separate versioned Moto trial](moto.jsonl) uses two 8 MiB parts. Reproduce with `python -c 'from experiments.m70.s3 import run; run(3)'`. One measured sample after two warmups is a smoke check only. Native includes a resume status check and SQL. Both columns are cumulative times in ms, first through write and then through verification. No live throughput inference is justified.

[Candidate repeat](candidate.jsonl) after API review passed all four relative budgets with medians of 16.14 ms write, 5.24 ms read, 164.64 ms SQL resume and 45.05 ms disk resume. Only read met the absolute target.
