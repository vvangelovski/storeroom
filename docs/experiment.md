# Reproduce a rainfall experiment

Which measurements produced a weekly rainfall total? Save the exact input
and result together, correct the original records and check the old total
from a portable copy.

Use Python 3.12+ with SQLite, a POSIX shell and a private local disk.
Follow only [Install in isolation](local-note.md#install-in-isolation)
from the checkout root. Run every block below in the same temporary
directory with the environment active. This uses plain Python. The
[Django application](getting-started.md) is a separate optional path.

## Select the input

A draft collects files before readers can open the set. Pinning copies the
chosen revision so a later correction cannot change this run.

```sh
python -I - <<'PY'
from storeroom.core.repository import LocalRepository
from storeroom.core.bundles import Draft

records = LocalRepository.create("weather")
records.publish("field", "rain-mm", b"2 0 4 1 3 0 2", request="week", expected=0)
draft = Draft.create("week-one", "field")
entry = draft.pin("rain.txt", records.load("field", "rain-mm"), 1)
records.publish("field", "rain-mm", b"2 0 4 1 3 0 5", request="fix", expected=1)
print("pinned", entry.revision, "current", records.load("field", "rain-mm").head)
PY
```

Expect `pinned 1 current 2`. Keep the draft for the next process.

## Finish the run

Use the recorded revision to compute the sum. Stage the result as a binary
stream. Save the manifest receipt separately so you can check the transfer
even if someone changes the entire exported file.

```sh
python -I - <<'PY'
from io import BytesIO
from pathlib import Path
from storeroom.core.repository import LocalRepository
from storeroom.core.bundles import Draft

draft = Draft.resume("week-one", "field")
pin = draft.manifest.entries[0]
values = LocalRepository("weather").load("field", pin.key).read(pin.revision)
total = sum(map(int, values.split()))
draft.stage("total.txt", BytesIO(str(total).encode()))
receipt = draft.manifest.receipt
Path("receipt.txt").write_text(f"{receipt.size} {receipt.digest}", encoding="ascii")
run = draft.publish()
with open("week.bundle", "xb") as target:
    run.export(target)
print("saved", total, "mm")
PY
```

Expect `saved 12 mm`. This disposable example keeps both files nearby.
In real use protect the receipt independently and give the recipient
a trusted copy. Anyone who can replace both can substitute a different run.

## Check the result in another directory

The copy needs no connection to the original repository. Recompute from
its input and compare with its result. Only parse the expected numbers.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.bundles import Snapshot
from storeroom.core.content import ContentId

size, digest = Path("receipt.txt").read_text(encoding="ascii").split()
receipt = ContentId(int(size), digest)
with open("week.bundle", "rb") as source:
    Snapshot.from_export("replay", "field", receipt, source)
copy = Snapshot.open("replay", "field", receipt)
total = sum(map(int, copy.read("rain.txt").split()))
assert total == int(copy.read("total.txt")) == 12
print("reproduced", total, "mm")
PY
```

Expect `reproduced 12 mm`. A total of 15 suggests you used the corrected
head. For a reused directory or a failed check see [bundle recovery](bundle-guide.md).
See the [API](bundles.md) for format limits.

## Finish safely

Run this from the same temporary directory. It returns to the checkout
and prints the disposable directory. Inspect it and delete only that
directory once you have finished the exercises.

```sh
deactivate
cd - >/dev/null
printf '%s\n' "$work"
```
