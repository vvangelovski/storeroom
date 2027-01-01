# Rehearse a private restore

Can you recover all twelve freezer readings after a writer exits and a
backup falls behind the receiver? Try it in about two minutes. This
checkout includes the drill and verifier. PyPI 0.1.0b2 alone does not.

## Run your first recovery

Start in a clean checkout beside `pyproject.toml`. Use Linux with
`/proc`, GNU `timeout`, Python 3.12+, SQLite, private writable temporary
space and an environment with Django 5.2 or 6.x already installed.
Use a fresh shell without project settings, service variables or credentials.
The first test uses just Python's standard library.

~~~sh
python -ES -m unittest -v tests.test_snapshot
python -m django --version
timeout 30 python -m ci.recovery
~~~

Look for four tests with `OK`, your Django version and these lines among
the samples. The last line starts with `recovery_seconds` and a variable time.

~~~text
writing after exit 73, two retries, one revision
stale worker fenced, 12 receiver identities
refused corruption, truncation and wrong tenant
~~~

Expect zero missing publications, one repaired hold, zero pending events
and zero extra simulated effects. Exit 73 belongs to the child that saves
and syncs the first file before SQL acknowledges storage. The parent
should exit successfully. Rerun to reset. Each run creates fresh temporary
data and removes it on normal exit. After a hard timeout keep any leftover
directory private and separate from the next attempt.

## Follow the checks

1. Reopen the interrupted upload. Two local threads retry finalization
   with the same identity. Both must see the same revision. Eleven spaced
   appends complete the log. Samples at 0, 4, 8 and 12 show elapsed and
   process CPU seconds, peak resident KiB and open descriptors.
2. Retain the first reading for seven days. Close SQLite and copy the
   idle database and media together. Add a hold on reading two after
   backup. Save the hold evidence and receiver identities outside the copy.
   A replacement lease injected during delivery prevents an old worker
   from acknowledging the event.
3. Reject damaged copies and wrong scope. On a fresh copy,
   `ci/check_snapshot.py` opens closed SQLite read-only and compares
   publication rows, event membership, file inventory, digests and exact
   bytes with the twelve planned requests. It knows only this fixture's
   layout. Never use immutable mode on changing databases or ignore sidecars.
4. Keep dispatch blocked until the pinned hold export reconciles.
   Check the retention date and both withdrawal refusals. Replay twelve
   events against the saved identities, reconnect and check again.
   A set models an idempotent receiver. Real receivers need durable
   deduplication tied to their effects.

## Decide when to stop

For an incident, [choose a recovery point](disaster-recovery.md) with
the owner. Pause writes, cleanup and dispatch, preserve originals and
restore into isolation. Obtain the expected tenant, requests, trusted
digests and latest protection records independently. Check every version
and copy. Compare gaps with the accepted recovery point. If evidence
disagrees, keep access closed and try another consistent backup.
[Reconcile holds](recovery.md) before resuming deliveries. Account for
receiver receipts and obtain owner approval before reopening.

If Python cannot find `ci`, check your directory. For missing Django,
activate the optional environment. For missing `/proc`, unsupported
directory sync or repeated SQLite locks, stop and check the isolated
Linux filesystem. A timeout or failed assertion is a failed drill.
Keep the traceback private and investigate before retrying.

The local thresholds are 1–15 seconds for the paced loop, at most
256 MiB peak resident memory and 32 descriptors at sample points, and
under 10 seconds from copying the restore target through final verification.
The recovery timer excludes backup creation, locating evidence, negative
controls and operator decisions. These tiny checks cannot establish
long-run stability, recovery guarantees, power-loss durability, server
locking or provider behavior.
