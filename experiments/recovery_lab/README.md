# Offline recovery lab

Local research against 1789799258abdbea42fc6a89c09f0e13eb6e2992. See [pre-run expectations](PLAN.md). Execute explicitly in dedicated interpreters from the repository root. Django settings are private to the lab. No existing project settings or database are needed.

```sh
export PATH=/runstate/home/tools/bin:$PATH
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1
export HYPOTHESIS_STORAGE_DIRECTORY=/tmp/lab-hyp RAYON_NUM_THREADS=1
(cd experiments/recovery_lab && sha256sum -c SHA256SUMS)
ruff check experiments/recovery_lab
ruff format --check experiments/recovery_lab
mypy --cache-dir=/tmp/recovery-types --strict experiments/recovery_lab/oracle.py
python -m experiments.recovery_lab.run -rA
python -m experiments.recovery_lab.restart
```

Python 3.13.18, Django 5.2.20, pytest 9.2.0, Hypothesis 6.179.0, Ruff 0.17.8 and mypy 2.5.0. Two clean runs each passed 31 cases plus four ordered restart phases. To reproduce the normalized SHA-256, concatenate the lines beginning with PASSED and a space from the first command running Python with all four stdout lines from restart, retaining newlines. Both yielded `cbc8799721f9108e9c080218c79b121c3bd294e27e209625477841880945f7eb`. This checks result identity, excluding wall clock, temporary paths and database timestamps. Source hashes are separate. Passing characterization tests explicitly include undesirable outcomes.

## Evidence map

| Area | Observed on public Python APIs with temporary SQLite and local fake storage | Remaining boundary |
|---|---|---|
| Write and publish | Before-write absence and partial writes blocked. Lost save reply recoverable at known key. Failed event insert or commit rolled back head, revision and outbox together. Post-commit reply loss replayed once. | No real crash or journal durability claim. |
| Renames and inventory | [Cancelled receipt loss](issues/03-rename.md). Lost copy reply leaves a visible canonical orphan even after successful retry. | Other prefixes and hidden versions outside inventory. |
| Repair | [Duplicate worker](issues/05-workers.md). Wrong tenant token and unrelated replica rejected. Same key in second tenant still read its own bytes. | Serial callbacks only. No parallel locks or page starvation inference. |
| Protection | [Last part collection](issues/01-collection.md). Independent holds and retention block withdrawal after repair. | Published physical delete unsupported. Missing objects are fixture faults. |
| SQL and object skew | [Earlier SQL](issues/02-backup.md). Missing primary with newer SQL detected. | No completeness proof, cross-region restore or point-in-time guarantee. |
| Migration | Interrupted 0006 rolled back both columns, preserved one historical SQL part, resumed through 0007 and assembled. Failed cutover resumed from copied. Damaged checkpoint rejected, fresh batch worked after rollback. Missing original blocked rollback. | SQLite transactional DDL only. No simultaneous placement changes. |
| Caller replay | [Restore after source promotion](issues/04-restore.md). Direct publish preserved original request identity. | Trusted application API only. HTTP, native multipart and external stages untested. |

**Model-only evidence.** The independent journal represents one initial revision per tenant, tracks returned receipts, expected placement and protection decisions, and compares counts and bytes. Four bounded Hypothesis mutations challenge visibility, duplicate accounting, receipt loss and placement. A separate local replacement of the public read returns wrong bytes and triggers the visibility assertion. Multi-revision restore, restart and operational diagnostics use explicit assertions outside this model. No exhaustive state-space claim.

**Simulated provider.** test_lock_gap calls real lifecycle.enforce against a single-version in-memory retention acknowledgement. A failed SQL commit leaves the fake lock visible to preview and no local confirmation. Withdrawal succeeds before reconciliation. Repeating apply records the lock and blocks withdrawal, consistent with docs/transfers.md. Real immutable storage enforcement, expiry and provider failure semantics remain unverified. Read corruption and missing objects are deterministic local changes. No cloud calls.

Ranking prioritizes irreversible loss of fixture bytes and policy history over attribution, acknowledgement and worker interruption. The first two reports cover operational risks beyond guarantees of the content APIs.
