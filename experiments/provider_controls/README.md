# Post-review checks

The phase 1 provider_lab directory is frozen evidence at 0e770d6. Its
Witnesses tests intentionally assert earlier behavior. Use the independent
tests.test_provider_safety suite for current behavior. ScopedMemory extends
the historical double with per-bucket, per-key and per-version deadlines.
It only models acknowledgements. No physical retention is enforced.

From the checkout root in the offline test environment

```sh
export PATH=/runstate/home/tools/bin:$PATH RAYON_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
unset STOREROOM_PG STOREROOM_S3
python -m unittest experiments.provider_controls.check
python -m django test --settings=tests.settings --parallel=1 tests.test_provider_safety tests.test_hardening tests.test_policies.Delivery
python -m tests.outbox_restore
python -m tests.recovery_restart
python -m django test --settings=experiments.provider_lab.settings --parallel=1 experiments.provider_lab.cases.Profiles
```

The outbox drill deliberately interrupts the SQLite migration marker, checks
the prior event and retries on a new connection. It restores an earlier
database while the receiver survives, then compares reused sequence numbers
with the token-based key. These tests make no inference about live SDKs,
non-SQLite DDL, actual concurrent workers or durable receiver transactions.
