# Collection API

Import from `storeroom.core.collections`. Use a private, trusted directory,
one local SQLite database per collection and one writer. The caller handles
authorization, backup and input offsets. Start with the [tutorial](collection.md).

| Call | Contract |
| --- | --- |
| `Collection.create(path)` | Create a fresh version 1 file at a pathlib.Path in an existing directory. |
| `Collection(path)` | Open an existing collection on first operation. Missing files are never silently recreated. |
| `Partition(source, period)` | Two exact labels. Dates are application conventions. |
| `store.append(part, items, after=point)` | Consume ordered (ID, bytes) pairs into one partition pack. Return the committed Checkpoint. |
| `store.snapshot(point=None)` | Capture the current head or validate a saved Checkpoint and return a Snapshot. |
| `view.point` | Immutable Checkpoint(collection, number, digest). Batch zero is empty. Save with dataclasses.asdict and reconstruct with keyword arguments. |
| `view.ids(part)` | Iterate IDs in input order across matching batches through this checkpoint. |
| `view.read(key, start=0, stop=None)` | Seek by ID and read bytes from start inclusive to stop exclusive. Stop defaults to length. Both bounds must be inside the entry or at its end. |
| `view.scan()` | Verify pack layout, entry digests and manifest chain through the checkpoint. Return the entry count. |

Labels and IDs use 1–64 lowercase ASCII letters, digits, underscores or
hyphens, beginning with a letter or digit. IDs are unique across partitions
and independent of content, offsets and batch order. There is no update
or delete operation. Each commit adds 1–512 entries totaling at most
4 MiB including zero-length values. Budget for buffer copies and SQLite
cache. Keep the input iterable bounded too.

One transaction publishes bytes, offsets, sizes, SHA-256 digests and the
next checkpoint. The manifest binds the previous digest, partition and
ordered index. Repeating the same batch after the same point returns its
original checkpoint even after further commits. A different successor or
duplicate ID raises ValueError. Replay compares the manifest digest only.

Full reads verify the individual digest. Partial reads trust the index and
skip hashing the rest. Scans read at most 64 KiB of payload at a time and
retain one batch of metadata. Scan against an independently saved point
before trusting a restored file. A digest stored beside data cannot
authenticate a replacement database. See [recovery](collection-guide.md).
