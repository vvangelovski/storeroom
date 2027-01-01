# Reopen a packing list after Python exits

Keep a small note on your own disk, correct it and recover the original.
You need a POSIX shell, Python 3.12+ with SQLite, venv and pip, a local
checkout and a private writable local disk. No Django or server is needed.
For an introduction to revision numbers see [the in-memory note](standalone.md).

## Install in isolation

Start at the checkout root beside pyproject.toml. Use a disposable copy so
build files stay outside the checkout. Run all blocks in the same shell.

```sh
work=$(mktemp -d)
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -m pip check
```

Expect `No broken requirements found.` If pip cannot install the build
dependency, check access to the public setuptools package or use a local
wheel cache. Stay in the temporary directory. The isolated interpreter
below imports the installed package.

## Write and close

Create a new directory once. Zero means you expect an empty list.
Keep the request ID and original inputs until you know the edit succeeded.

```sh
python -I - <<'PY'
from storeroom.core.repository import LocalRepository

store = LocalRepository.create("packing")
first = store.publish("north", "trip", b"tea", request="start", expected=0)
second = store.publish("north", "trip", b"tea and rice", request="add", expected=first)
print(second, store.load("north", "trip").read(second))
PY
```

Expect `2 b'tea and rice'`. Python has exited. The directory now contains
the files and their SQLite index. If it already exists, leave it intact and
start the lesson again in a fresh temporary directory.

## Reopen and replay

In the same shell, open the existing directory. Restore by adding a copy
so the correction remains available. Simulate a delayed retry of the edit.

```sh
python -I - <<'PY'
from storeroom.core.repository import LocalRepository

store = LocalRepository("packing")
third = store.restore("north", "trip", 1, request="undo", expected=2)
retry = store.publish("north", "trip", b"tea and rice", request="add", expected=1)
note = store.load("north", "trip")
print(list(note.history()), note.read(third), "retry", retry)
assert third == note.head == 3 and retry == 2
PY
```

Expect `[3, 2, 1] b'tea' retry 2`. A changed request or stale edit raises
Conflict. Follow [recovery and schema changes](local-guide.md) before cleanup.
See the [repository API](repository.md) for limits.
Try [sharing one packing list across trips](deduplication.md) before cleanup.

## Clean up

After the optional guide, in that shell, leave the environment and print
the disposable location.

```sh
deactivate
cd - >/dev/null
printf '%s\n' "$work"
```

Verify the printed directory contains only this lesson's source copy,
environment and packing store. Delete that directory with your file manager
only when you no longer need the history.
