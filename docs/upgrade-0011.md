# SQLite rollout and rollback for 0011_pending_copy

Start at 0010_restore_source. Migration 0011 adds a private PendingCopy
table and an index on upload and id. No upload, hold, revision, part or
event is rewritten. The migration cannot recover earlier unrecorded names.
The reverse guard ships in the current 0011 migration file. An installation
that already applied 0011 needs the current code for the guard, with no
schema reapplication. Older checkouts may lack this safeguard.

## Before the maintenance window

1. Rehearse on isolated disposable copies. Record the deployed code, database
   and migration state. Verify that every tenant has independent current
   [hold evidence](recovery.md#reopen-a-restored-database-safely) and that
   private media, alias configuration, external staging and SQL backups can
   be restored together. Keep an independent record of pending locators,
   event payloads, receiver effects and outstanding requests.
2. Pause traffic, writes, moves, dispatch, recovery workers and cleanup.
   Drain in-flight operations or inventory their exact tokens and leases.
   Fence old processes. Take a consistent cold backup after quiescing,
   including any SQLite journal state. Keep it separate from the rehearsal.
3. Record per-tenant revision heads, tokens, holds, release history, retention,
   pending names, part counts, pending outbox IDs and attempts. Verify
   available primary bytes. A damaged primary is a reason to suspend
   cleanup and investigate, even if a replica exists.
4. Review the migration plan with the intended application and database
   settings. Stop on unexpected dependencies or an inconsistent schema.

```sh
python manage.py showmigrations storeroom
python manage.py migrate storeroom 0011 --plan
```

## Migrate receivers before allowing delivery

Keep the deployment namespace stable. For each previously accepted
publication, recover the original payload from the receiver or trusted
history. Compute its identity with the same helper the new consumer uses.

```python
from storeroom.outbox import publication_key

identity = publication_key(deployment, original_payload)
```

Backfill the receiver's unique ledger with the deployment, tenant, event
type and upload token as separate fields. Preserve business effects and
flag contradictory payloads for manual review. A backfill records effects
that have already happened. It must not execute them again. For new
deliveries, record the key and the effect atomically on the receiving side.
Acknowledge only after commit. Repeated payloads for a committed key must
have no further effect. Account for all still-leased and delayed attempts.

An older receiver keyed only by deployment and event id can miss a new
upload and repeat an old one after SQL rollback. In the drill, A is sent
twice as id 1. After restore B gets id 1 twice and A gets id 2. The old
ledger applies A twice. With A backfilled, the new ledger applies only B
after restore. A fresh empty ledger repeats A. Do not mix independent old
and new ledgers. If only numeric IDs survive, stop dispatch until trusted
records resolve the ambiguity. Reversing SQL does not undo receiver effects.

## Upgrade and reopen

With writers fenced, run the reviewed migration. Reopen from a fresh process.

```sh
python manage.py migrate storeroom 0011
python manage.py showmigrations storeroom
```

Check the applied marker, table and index on the intended SQLite database.
For example, in the Django shell for the default database

```python
from django.db import connection
from storeroom.models import PendingCopy

with connection.cursor() as cursor:
    constraints = connection.introspection.get_constraints(
        cursor, PendingCopy._meta.db_table
    )
print(constraints["storeroom_copy_by_upload"]["columns"])
print(PendingCopy.objects.count())
```

Expect upload_id and id in that order. On a first upgrade with writers
still stopped the count should be zero. After an interruption reconnect
and inspect both schema and migration marker. Retry only from consistent
0010. If both are already at 0011, verify the state before proceeding.
If they disagree, stay fenced, preserve the failed copy and investigate.
Do not fake a migration or discard tables to force a retry.

Compare the preflight records. A blank legacy initial_storage still uses
the original reservation alias on replay. A null restore_source cannot
prove a historical restore identity. Check the original business record
before creating a new request. For interrupted writes use
[locator recovery](recovery.md#recover-a-provider-rename). Repeating
recover_locator after success returns False. An interrupted replica save
can leave a separate receipt per attempt. A later successful copy does
not resolve earlier receipts. Inspect them using
[private copy inventory](maintenance.md#investigate-uncertain-copies).

On database restore configure a fresh incident and independently trusted
digests before reopening. Follow the [reconciliation procedure](recovery.md#reopen-a-restored-database-safely).
Dispatch now requires tenant clearance when recovery settings are present.
Clearance does not establish receiver consistency. Keep dispatch paused
until both checks succeed. A legal hold prevents withdrawal, not delivery
of an authorized publication event. A healthy content audit alone cannot
prove that all holds survived. Confirm primary integrity, authorization,
receiver readiness and the tenant roster before enabling traffic. Resume
workers in controlled steps and enable cleanup last.

## Rollback decision

Stop all processes again and preserve a fresh snapshot of post-upgrade
state. Prefer rolling forward if writes or deliveries occurred. Rehearse
any downgrade with the current migration code in isolation. Inspect all
tenants and any dependent applications. Check the reverse plan before
authorizing a change.

```sh
python manage.py migrate storeroom 0010 --plan
```

If any PendingCopy rows remain, the reverse operation raises
IrreversibleError before removing its index or table. Keep 0011 and
investigate each private receipt. Exporting rows alone does not clear
the guard. There is no automatic disposition or deletion procedure.
Do not bypass the guard by running an older migration file.

Only with an empty receipt table, compatible code and a reviewed plan,
the isolated downgrade command is `python manage.py migrate storeroom 0010`.
It removes the empty table and index. Recheck the marker and all protected
state, then switch to compatible code while still isolated. Do not run
current receipt-dependent operations against 0010. Earlier releases may
lack the dispatch guard. Keep the receiver's stable ledger and maintain
external isolation. Restoring an older backup instead requires a new
incident and reconciliation of every intervening write and delivery.

## Reproduce locally

From the checkout root with Django 5.2, run one command at a time.
These drills configure disposable databases and temporary local files.

```sh
python -m tests.upgrade_0011
python -m tests.outbox_restore
python -m tests.outbox_cutover
```

The first drill uses five serial interpreters and historical 0010 models.
The second interrupts migration recording and checks retry. The third
compares consumer effects across a restored sequence. They do not prove
physical crash durability, real receiver transactions or online upgrades.
