# Recover an edit and rehearse a schema change

Use the active environment and temporary directory from the
[packing list lesson](local-note.md) before cleanup. These examples use
only its disposable data. Stop other writers first.

## Review a competing edit

An editor who saw revision two could overwrite the restored note by
guessing a newer head. Instead, read the current note before deciding
whether to combine the changes. Run in the lesson shell.

```sh
python -I - <<'PY'
from storeroom.core import Conflict
from storeroom.core.repository import LocalRepository

store = LocalRepository("packing")
try:
    store.publish("north", "trip", b"coffee", request="swap", expected=2)
except Conflict:
    current = store.load("north", "trip")
    print("review", current.head, current.read(current.head))
else:
    raise AssertionError("Expected the restored note")
PY
```

Expect `review 3 b'tea'`. For a revised edit, use a fresh request ID
and the head you reviewed. If Python died or a reply was lost, reopen
the store and repeat the **original** operation with identical arguments,
including its old expected head. A committed request returns its number.
An uncommitted request may succeed or encounter a competing edit.

## Roll back and upgrade a copy

With all processes stopped, copy the **whole** store including any SQLite
side files. Use the copy to check both schema directions and the saved
receipt. Run once in the same shell.

```sh
python -I - <<'PY'
from shutil import copytree
from storeroom.core.repository import LocalRepository

copytree("packing", "packing-test")
for target in (1, 2):
    LocalRepository("packing-test").migrate(target)
    check = LocalRepository("packing-test")
    assert check.version == target
    assert check.publish("north", "trip", b"tea", request="start", expected=0) == 1
    print(check.version, check.load("north", "trip").read(3))
PY
```

Expect `1 b'tea'` then `2 b'tea'`. Version two adds a restore-source
index. Returning to one drops just that index. Both retain every revision.
For real changes keep a separate verified backup, reopen and check the
version after interruption, and switch to a verified complete copy if
recovery fails. Never combine files and an index from different backups.
Include packing-test in the [lesson cleanup](local-note.md#clean-up).

## Troubleshooting

* **Missing directory or index** — check your working directory and permissions.
  Opening an existing store never initializes a replacement.
* **Database locked or disk full** — stop other writers or free space outside
  the store. Retry the original request. Interrupted writes may leave private
  files without a committed row. They consume space and can contain sensitive
  data. Preserve them with the backup. Never infer revisions from filenames
  or delete individual files to free space.
* **Unverified, SchemaError or SQLite damage** — stop writes, keep the full
  directory for diagnosis and check a known good backup in isolation. Use a
  compatible reader for an unknown version. Never edit version markers by hand.
