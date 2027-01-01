# Store one packing list for two trips

Two trips start with the same supplies. Keep separate edit histories while
saving the original bytes only once per tenant. A stored sequence of bytes
is called a blob.

Use plain Python 3.12+ with SQLite on a private local disk. Follow
[Install in isolation](local-note.md#install-in-isolation) from the checkout
root first. Stay in that temporary directory with the environment active
for every block below. No Django, browser or analytics package is needed.

## Identify the bytes

Read a binary stream in small pieces. A different chunk size gives the
same identity. Adding a newline changes the actual bytes.

```sh
python -I - <<'PY'
from io import BytesIO
from storeroom.core.content import ContentId

supplies = b"tea and rice"
item = ContentId.from_stream(BytesIO(supplies), chunk_size=3)
assert item == ContentId.from_bytes(supplies)
assert item != ContentId.from_bytes(supplies + b"\n")
print(item.size, len(item.digest))
PY
```

Expect `12 64` for the byte count and number of hexadecimal characters
in the SHA-256 digest. Open real files in binary mode to preserve line endings.

## Share a copy and replay an edit

Create a fresh store once. Each trip starts at head zero. A second editor
can retry the same request after reopening the directory.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.content import ContentId
from storeroom.core.repository import LocalRepository

store = LocalRepository.create("trips", deduplicate=True)
data = b"tea and rice"
item = ContentId.from_bytes(data)
for trip in ("lake", "hill"):
    assert store.publish("north", trip, data, request="pack", expected=0) == 1
second = LocalRepository("trips")
assert second.publish("north", "lake", data, request="pack", expected=0) == 1
store.verify("north", item)
print(store.references("north", item), len(list(Path("trips/files").iterdir())))
assert store.references("south", item) == 0
store.publish("south", "lake", data, request="pack", expected=0)
store.restore("north", "lake", 1, request="repeat", expected=1)
print(store.references("north", item), store.references("south", item))
PY
```

Expect `2 1` then `3 1`. Two north revisions share one file. The retry
adds nothing. South gets its own file, and restoring adds a third north
reference. Counting files works only in this fresh example. After a
failure or repair there can be extra files.

If trips already exists, preserve it and start again in a new temporary
directory. For a stale edit, [review the current head](local-guide.md#review-a-competing-edit).
Continue to [check and repair shared bytes](blob-recovery.md) or follow
[clean up](local-note.md#clean-up), including trips in the disposable directory.
