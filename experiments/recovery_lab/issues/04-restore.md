# 4. Restore retry depends on current source placement

Medium impact on idempotent acknowledgement. Observed at api.restore in api.py line 89 and the existing-intent comparison in documents.reserve.

```sh
python -m experiments.recovery_lab.run -k 'restore_retry or stream_retry' -rA
```

Publish revision 1. Restore it with expected head 1 and request again. Commit the append, then raise an error instead of returning the commit acknowledgement. Replicate and promote revision 1 to backup. Fetch revision 1 again and repeat the same restore arguments. The helper now derives backup from the source. The existing intent recorded default. Reserve raises Conflict for different metadata. The committed revision 2 and its event remain unique and both revisions read abc.

Without promotion the retry returns revision 2. Direct stream retries survive lost replies at reservation, save and publication, while changed input is rejected. Destination drift is sufficient to explain the difference. Lost acknowledgement motivates replay but a successful first call followed by promotion also changes the derived input.

Check the existing authorized request and revision before starting another append. Consider persisting source identity and original destination together for restore retries. Keep metadata mismatch rejection for genuinely changed intent.
