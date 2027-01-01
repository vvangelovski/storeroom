# Try Storeroom and keep your originals

Start with a packing list in five minutes. If you have Django, spend another
ten minutes moving three synthetic orders. You'll lose a receipt on purpose,
recover it and prove you can still read every original.

Use a trusted checkout, a POSIX shell and Python 3.12+ with SQLite. Start
beside pyproject.toml and stay in the same shell. No install or server is
needed for the first step. The example modules, hashed command preview,
expanded receipts and `--verify` are **checkout only**. PyPI 0.1.0b2 has the
[standalone API](local-note.md), Django FileField preview and apply, and the
low-level attachment adapter. It doesn't ship this lab.

## Save your first note

```sh
python -ES -m examples.first_note
```

Look for `revision 2 tea and rice`. Python saved tea, added rice, reopened
the directory and retried the same edit. The retry returned revision 2.
The example checks both revisions before removing its temporary directory.
To keep your own history, try [reopening a note](local-note.md).
If Python can't find examples, check your directory. If SQLite is missing,
use a Python build with sqlite3.

## Make a private Django lab

Use an environment with Django 5.2 or 6.x already installed. No project
settings, provider account or attachment package are needed. Check the
version first. If the import fails, activate the prepared environment
before continuing. Use only a fresh private local directory you control.

```sh
python -m django --version
umask 077
work=$(mktemp -d)
lab="$work/orders"
python -m examples.adoption "$lab" init
python -m examples.adoption "$lab" legacy
```

Expect `3 legacy orders ready`, then these original lines.

```text
north lot 31
north lot 42
south lot 31
```

The lab makes its own SQLite database and private media under `$lab`.
There is no public media route. Keep the directory and ledgers private.
For a safe reset, repeat this section with a fresh work directory. Existing
directories are refused by init. Keep the old one until you've checked it
and remove only your disposable lab and receipts when finished.

## Inventory before writing

```sh
python -m examples.adoption "$lab" preview > "$work/before.jsonl"
cat "$work/before.jsonl"
```

Look for three JSON lines with status `preview`, size 13 and different SHA-256
digests. All three files are named order.txt. The first is
`north/31/order.txt` and maps to `contracts.contract:legacy:1` inside north.
The preview reads the whole source without reserving or publishing. Compare
counts and paths to the owner's list before continuing.

## Lose a receipt and start again

```sh
python -m examples.adoption "$lab" interrupt || echo "Check the interruption message"
python -m examples.adoption "$lab" legacy
```

Continue only if you saw `Injected interruption before first receipt. Replay apply.`
and all three original lines. The process exited after publishing the first
order but before reporting it. Reading through the old field is our rollback.
No cleanup or database rewind is needed.

```sh
python -m examples.adoption "$lab" apply > "$work/copied.jsonl"
python -m examples.adoption "$lab" verify > "$work/verified.jsonl"
cmp "$work/copied.jsonl" "$work/verified.jsonl"
python -m examples.check_import "$work/before.jsonl" "$work/verified.jsonl"
python -m examples.adoption "$lab" legacy
```

Require successful exits, silent cmp, `3 orders match` and the same three
originals. Each verified row has number 1. Replay apply with the same inputs
to get the same receipts. Verify reads source and destination again and
checks the single revision and request. It scans current rows only. Always
compare to the saved preview to detect disappeared rows or renamed paths.

## Try a completed attachment

```sh
python -m examples.adoption "$lab" attachment
python -m examples.adoption "$lab" attachment
```

Expect `north delivery:17 verified 1` twice. This local fixture supplies the
file and completion flags to `documents.import_attachment`. It keeps
delivery.txt intact. Its callback checks only the fixed destination. It doesn't establish source
ownership or exercise the optional third-party package.
For an authorized active, completed django-attachments-framework 0.1.0
object, follow the same steps in examples/adoption.py. Check ownership
and status before reservation, map a stable tenant and attachment ID,
reserve the measured bytes, copy only a reserved upload, finalize with
fresh authorization and reopen the revision. Reject deleted or incomplete
objects. Never infer tenant from a filename or trust a client-supplied ID.

## Decide whether to switch reads

| Starting point | Who owns the decision | Supported rehearsal |
| --- | --- | --- |
| Python bytes | Local user | Keep a standalone repository. No automatic Django conversion. |
| Django FileField | Source owner approves reads and freezes rows and files | Copy each populated field into an empty document. Keep original links. |
| Completed attachment | Application owner checks tenant and access | Explicit adapter per object. Keep original metadata and permissions separately. |
| Existing Storeroom history | Operator with a consistent backup | Follow [upgrade guidance](upgrade-0011.md). Don't reimport over history. |

For a private local project, use the [Django setup](getting-started.md)
and [application API](application.md). The management command takes
`storeroom_import app.Model field --tenant north`. Use a simple text tenant,
a stable primary key, unfiltered managers, trusted local paths and an
exclusive destination namespace. The command detects rows visible to the
base manager but hidden by the default manager. Rows hidden by both are
invisible, so reconcile against an independent owner inventory.
Blank fields are skipped. Keys combine
lowercase model label, field and primary key within tenant (128 characters
maximum). Keep request `legacy-v1` fixed. The operator must authorize the
whole tenant before preview. The command doesn't enforce per-user access.

1. Back up metadata and bytes together. Freeze changes and deliveries.
   Capture preview privately, check counts, and confirm destination ownership.
   Preview checks source readability only. Budget for repeated reads,
   temporary snapshots and another copy.
2. Repeat with `--apply`, then separately with `--verify`. Preserve each
   ledger. Check exit codes before comparing. The batch commits per file.
   Receipts are private comparison data, without signatures or tamper protection.
3. Only after independent comparison and owner approval, switch application
   reads using the verified tenant and key mapping. Keep writes frozen through
   the rollback test. Route reads back to original fields if checks fail.
   After new writes, reconcile those changes before any rollback. Retain
   originals and copies according to the owner's retention rules.

| Problem | Recovery |
| --- | --- |
| Missing file, hidden rows or empty ledger | Stop. Confirm tenant, manager visibility, path, read permission and backup. Restore the frozen input before replay. |
| Conflict, changed digest, extra history or mismatched ledger | Keep reads on originals. Investigate both copies and mapping. Don't change the request to force another write. |
| Interrupted during storage, missing receipt or failed scan | Inspect [upload recovery](recovery.md). Replay confirmed copies with identical inputs. Resolve uncertain writes and quarantines before resuming. |
| Wrong lab or existing directory | Check the shell variables and use a new temporary directory for another run. Never point the lab at existing application data. |
