# Keep a note in Python

## 1. Install from the checkout

Start in the directory containing pyproject.toml with Python 3.12 or newer.
Use a fresh virtual environment. On Windows activate with `.venv\Scripts\activate` in Command Prompt.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
python -m pip check
```

The distribution is called **django-storeroom**. Its Python package is **storeroom**.
Save the next two blocks in order as `note.py` outside the checkout so you exercise the installed package.

## 2. Save two revisions

Start at head zero. Give each new operation a unique request ID. Pass the last head you saw to detect a stale edit.

```python
from storeroom.core import Document

note = Document("north", "packing-list")
note, first = note.publish(b"tea", request="create", expected=0)
note, second = note.publish(b"tea and rice", request="edit", expected=first)
print(second, note.read(second))
```

## 3. Restore and retry

Restoring adds a third revision. Repeating the original edit after losing its response returns its original number. Always keep the returned history.

```python
note, restored = note.restore(first, request="undo", expected=second)
print(list(note.history()), note.read(restored))
again, number = note.publish(b"tea and rice", request="edit", expected=first)
assert again is note and number == second
print("retry", number, "head", again.head)
```

Run `python -I note.py` from the directory containing the file. Expect

```text
2 b'tea and rice'
[3, 2, 1] b'tea'
retry 2 head 3
```

## If something goes wrong

* **Import failed** — check `python -m pip show django-storeroom` using the same interpreter. Django modules require the extra in the [Django tutorial](getting-started.md).
* **Conflict** — reload the latest history. Retry the identical request with its original expected head. For a changed edit, review the competing content and use a fresh request ID.
* **LookupError or Unverified** — check the requested number against history. Quarantine damaged data and recover from a trusted copy before continuing.
* **History disappeared** — these values live in memory. Two callers can independently branch from the same head. Your application must serialize updates and supply persistence and authorization. See the [API limits](core.md).

Next, [save the packing list on disk](local-note.md) to reopen it after Python exits.
