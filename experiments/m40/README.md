# Local transfer comparison

From the repository root on Python 3.12, install the checkout with
`python -m pip install '.[attachments]' 'Django==5.2.20'`, then run
`python -m experiments.m40.bench > trial.jsonl`. Allow at least 2 GiB of
temporary disk. The runner creates its own in-memory SQLite database and
temporary local media directory. No credentials or other Rooms are required.

[Recorded samples](local.jsonl) use Python 3.12.9, Django 5.2.20 and
django-attachments-framework 0.1.0 on Apple Silicon. Times are milliseconds,
reported as median / nearest-rank p95. Each row has two warmups followed by
30 measured write/read pairs. The runner shuffles method order each round
with a fixed seed and checks retrieved bytes outside the timed interval.

| Method | 64 KiB write | 64 KiB read | 8 MiB write | 8 MiB read |
|---|---:|---:|---:|---:|
| FileField | 0.440 / 0.623 | 0.142 / 0.188 | 2.903 / 4.338 | 1.140 / 1.438 |
| FileField + SHA-256 | 0.501 / 0.615 | 0.168 / 0.210 | 7.214 / 9.268 | 4.188 / 4.612 |
| Attachment | 0.545 / 0.623 | 0.204 / 0.238 | 3.318 / 7.182 | 1.149 / 1.501 |
| Storeroom single | 2.169 / 2.508 | 0.403 / 0.525 | 10.218 / 12.905 | 8.846 / 10.311 |
| Storeroom staged | 3.716 / 4.415 | 0.409 / 0.440 | 29.569 / 31.789 | 8.189 / 11.420 |

FileField wins on latency. Adding full readback and SHA-256 narrows the
8 MiB write gap to 3.004 ms. That baseline holds its expected digest in
memory and reads whole files. Storeroom persists the intent, checks the head,
publishes a revision and returns a verified, spooled snapshot. Both Storeroom
read paths are identical. Differences between those rows reflect run variation.

Input generation and whole-file digest preparation are excluded. Staging
includes splitting and hashing parts, assembly and publication. SQL cleanup
is excluded. Reads include database lookup and full materialization immediately
after writing, with warm filesystem caches. The JSON ms array lists write
median, write p95, read median and read p95. Samples are paired milliseconds.
This single-process test cannot predict network, concurrent, PostgreSQL or
S3 performance. See [the earlier failure experiment](../m1/README.md) for
rollback behavior of the original prototypes.
