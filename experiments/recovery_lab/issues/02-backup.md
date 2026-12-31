# 2. A verified audit can miss a later hold after rollback of SQL

High consequence under inconsistent restore. This is a recovery procedure limitation. Audit checks referenced content only.

```sh
python -m experiments.recovery_lab.restart
```

The essential sequence is publish, save closed SQLite database, add hold, restore the earlier database while retaining newer storage, audit, withdraw. The fixture also moves and reverts before restoring so a later copy remains. Withdrawal fails under the current held database. After restore the same tenant and token have a verified primary, no listed replicas and no hold. The later key appears in backup inventory. Withdrawal succeeds and reads become unavailable. This is logical withdrawal. No physical erasure was attempted by the API.

A content digest cannot date the restored policy state. Reconcile against independently retained hold, release and revision records before permitting writes or cleanup. Keep unexplained objects for investigation. Completeness with a second trusted ledger remains untested.
