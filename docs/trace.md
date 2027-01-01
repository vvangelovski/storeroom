# Trace a rainfall report

Which gauge readings produced a weekly total? Save the observations
and report as separate [bundles](experiment.md), then follow the report
back to its input and repeat the calculation.

Use plain Python 3.12+ with SQLite, venv and pip, a POSIX shell and a private
local disk. From the checkout root follow only [Install in isolation](local-note.md#install-in-isolation).
Run every command below in that same shell inside the temporary directory.
[Django](getting-started.md) is optional and separate.

## Record the calculation

A run connects a published bundle to the code, settings and earlier runs
that produced it. Write a local script so you can record its exact bytes.
Keep it unchanged for replay.

```sh
cat > rainfall.py <<'PY'
import platform
import sys
from io import BytesIO
from pathlib import Path
from storeroom.core.bundles import Draft, Snapshot
from storeroom.core.content import ContentId
from storeroom.core.lineage import Collection, Pin, Run

code = ContentId.from_bytes(Path(__file__).read_bytes())
versions = (("python", platform.python_version()),)
settings = (("unit", "mm"),)

def save(folder, name, data, parents=()):
    draft = Draft.create(folder, "field")
    draft.stage("rain.txt", BytesIO(data))
    bundle = draft.publish().manifest.receipt
    return Run("field", name, bundle, code, versions, None, settings, parents)

def report(folder, source):
    readings = Snapshot.open("gauge", "field", source.bundle).read("rain.txt")
    total = sum(map(int, readings.split()))
    return save(folder, "weekly", str(total).encode(), (source.pin,))

if sys.argv[1] == "record":
    source = save("gauge", "gauge", b"2 0 4 1 3 0 2")
    result = report("weekly", source)
    for run in (source, result):
        with open(run.name + ".json", "xb") as target:
            target.write(run.encode())
    pin = result.pin.receipt
    with open("weekly.pin", "x", encoding="ascii") as target:
        print(pin.size, pin.digest, file=target)
    print("recorded weekly")
elif sys.argv[1] == "repeat":
    size, digest = Path("weekly.pin").read_text(encoding="ascii").split()
    root = Pin("weekly", ContentId(int(size), digest))
    records = {n: (Path(n + ".json").read_bytes(), Path(n))
               for n in ("gauge", "weekly")}
    collection = Collection("field", records)
    source, result = collection.trace(root)
    print(source.name, "->", result.name)
    fresh = report("repeat", source)
    collection.check_replay(root, fresh, Path("repeat"))
    print(Snapshot.open("repeat", "field", fresh.bundle).read("rain.txt").decode(),
          dict(fresh.config)["unit"], "verified")
PY
python -I rainfall.py record
```

Expect `recorded weekly`. Two JSON files describe the runs. Protect
`weekly.pin` independently in real use. It holds the report record's
byte count and SHA-256 digest. Keeping everything together here is only
convenient for practice. No randomness is used, so the seed is `None`.

## Verify in a new process

```sh
python -I rainfall.py repeat
```

Expect two lines.

```text
gauge -> weekly
12 mm verified
```

The first line appears after both records and both bundles pass verification.
The second confirms the same result and run metadata from a fresh calculation.
Changing the script or Python patch version changes the recorded inputs.
A second repeat reuses a directory and fails. Start in a new temporary
directory for another round.

Try [restricting access](trace-guide.md) before cleanup. See the
[lineage API](lineage.md) for what the checks establish.

## Finish safely

From the same temporary directory return to the checkout and print the
directory to inspect. Remove only that disposable directory after review.

```sh
deactivate
cd - >/dev/null
printf '%s\n' "$work"
```
