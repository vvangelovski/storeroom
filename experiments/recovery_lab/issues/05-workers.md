# 5. Duplicate repair can terminate a worker page

Lower impact, safe refusal with a retry cost. Observed in workers.reconcile at workers.py line 67 and maintenance.repair at maintenance.py line 94.

```sh
python -m experiments.recovery_lab.run -k 'test_worker or hold_repair' -rA
```

Publish one revision, replicate once, remove the fake primary. Worker A observes missing primary and opens the good replica. Before returning its stream run worker B to completion. B repairs. A resumes with the previous observation and repair raises Conflict because the primary is healthy. A yields no result. A new invocation reports degraded because the old missing location is retained. The public read succeeds and the other tenant stays unchanged.

An equal-length damaged replica fails revalidation. A provider permission error propagates. A lost repair commit reply followed by direct retry also gives healthy-primary conflict. Holds survive repair and releasing one of two never enables withdrawal.

Re-audit after conflict before retrying or advancing a cursor. Avoid masking permission or integrity failures. Only a single selected row was exercised. Impact on a longer queue and actual parallel scheduling remains inconclusive.
