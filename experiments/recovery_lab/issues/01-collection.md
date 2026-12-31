# 1. Collection can discard the last intact payload

High recovery impact, stronger safety goal than the documented temporary-buffer contract. Observed through maintenance.collect at maintenance.py line 17. Run from the repository root with the README environment.

```sh
python -m experiments.recovery_lab.run -k test_collect -rA
```

Minimal sequence: put one SQL part containing abc, assemble and finalize it, remove the only object in the fake alias, then collect with age zero and apply enabled. No hold or rollback is necessary for the loss. Collection reports one removed part. The revision still exists, audit reports missing and the public read refuses it. No replica or part remains. Collection itself gives no warning about the missing primary. This is loss of the last recoverable fixture bytes, not evidence that collection deleted the primary.

Controls repeat with an intact object and with an active hold or future retention. Both protections block withdrawal, neither protects temporary parts. A failed collection commit preserves the part. Retry after success removes zero. The zero age makes a new part immediately eligible, bypassing the ordinary grace interval.

After restore, suspend cleanup until primary and independent backup checks pass. Preserve the staged data separately when checks fail. Consider a guarded collection mode. Verification alone cannot prevent later external deletion. No supported reconstruction of a published revision from SQL parts was assumed.
