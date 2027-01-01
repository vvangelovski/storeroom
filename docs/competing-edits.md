# Save two competing edits

Two people opened an empty rain log. One saved a reading while the
other was still typing. Try both saves in a predictable order so you
can decide what to show the second person. From the checkout root,
use Python 3.12 or later. This exercise uses a temporary local directory
and the standard library.

```sh
python -S - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from storeroom.core import Conflict
from storeroom.core.repository import LocalRepository

with TemporaryDirectory() as folder:
    path = Path(folder) / "notes"
    left = LocalRepository.create(path)
    right = LocalRepository(path)
    opened = right.load("east", "rain")
    print("saved", left.publish("east", "rain", b"7", request="a", expected=0))
    try:
        right.publish("east", "rain", b"8", request="b", expected=opened.head)
    except Conflict:
        latest = right.load("east", "rain")
        print("review", latest.read(latest.head), "alongside", b"8")
        # In this exercise the author chose to keep both readings.
        print("merged", right.publish("east", "rain", b"7,8",
                                      request="c", expected=latest.head))
    print("replay", left.publish("east", "rain", b"7", request="a", expected=0))
    print("head", left.load("east", "rain").head)
PY
```

You should see the first receipt again while the merged reading stays current.

```text
saved 1
review b'7' alongside b'8'
merged 2
replay 1
head 2
```

## Which edit wins?

The [local repository](repository.md) reserves one SQLite writer for
the database before checking the head. Commit makes the new revision
visible. Two distinct edits to the same tenant and key from the same
head can produce at most one new revision. Arrival order gives no
priority guarantee. A load sees a committed snapshot. Reload to see
a later commit. Two separate loads can see different heads.

* If a response is lost, repeat the exact request, including the original
  expected head, bytes or restore source. Identical concurrent retries
  can both receive the same number. [Check the history](check-history.md)
  before starting another edit.
* On `Conflict`, compare the saved intent and the current revision.
  Ask the author to review changes before submitting a fresh request.
  Another edit could win during review. Repeat the review if needed.
* If `sqlite3.OperationalError` reports `SQLITE_BUSY`, a writer or reader
  may be holding a lock. End your own long transactions. Allow a short
  bounded wait and retry the original intent within a deadline. Stop on
  persistent contention or other errors. A failed commit can leave an
  unused file. Preserve it for [inspection](local-guide.md).

## Using Django?

Two uploads can be reserved at the same head. Finalization checks the
head again. With the outbox enabled, revision, head, published state
and event commit together. A rollback can leave an earlier stored
upload ready for another authorized attempt. Event delivery is separate.
See [production guidance](production.md). Local SQLite checks do not
establish server database row locking or multi-host behavior.
