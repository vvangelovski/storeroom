# 3. Cancellation loses a returned alternate key

Medium impact, reproducible mismatch with the preservation comment in documents._store at documents.py line 143.

```sh
python -m experiments.recovery_lab.run -k 'cancel_in_save or save_metadata_failure or test_object' -rA
```

Reserve one upload. A faithful fake save writes abc under the requested name plus _alternate. Run cancel after the write but before save returns. Save then returns that exact alternate key. The conditional name update only accepts writing rows, so write returns normally while the cancelled row still references the absent original key. The journal detects a missing receipt. Finalize refuses publication, as required. The documented inventory pattern omits suffixed keys.

Without cancellation the new name is retained and replay publishes once. A failed SQL name update also strands the alternate key, with an explicit error. A failed stored-state update on an unchanged key allows recovery. These distinguish a discarded known receipt from a provider response that never arrived.

Preserve a returned locator against the same attempt even when cancelled, without making it publishable. For failed persistence use an independent provider inventory. Never infer ownership or authorize deletion by suffix.
