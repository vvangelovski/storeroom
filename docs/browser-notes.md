# Resume a rain journal edit

A connection drops after four bytes of a weather observation. Recover the
saved prefix, finish the entry and check its revision. Start with Python.
The optional second exercise uses a real browser with a simulated connection.

## Prepare a private workspace

Use a POSIX shell at the checkout root with Python 3.12+, SQLite, pip,
venv and a writable private disk. Keep the same shell throughout. The copy
keeps build files separate. No Django, browser or service is needed here.

```sh
checkout=$PWD
work=$(mktemp -d)
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -m pip check
```

Look for `No broken requirements found.` If installation fails, check your
public setuptools cache or package index access.

## Recover the offset

Run in the temporary directory. The trusted application supplies the
journal name and permission. The digest covers the complete observation.
Reopening the two stores simulates returning to the desk.

```sh
python -I - <<'PY'
from hashlib import sha256
from pathlib import Path
from time import time
from storeroom.core.repository import LocalRepository
from storeroom.core.transfers import Grant, Transfers, Upload

repo = LocalRepository.create("journal")
path = Path("drafts.sqlite")
data = b"Rain 7 mm"
edit = Upload("orchard", "rain", "monday", 0, len(data), sha256(data).hexdigest())
writer = Grant("orchard", "rain", "upload", int(time()) + 60)
service = Transfers(repo, path, quota=100)
service.exchange(writer, edit, "resume")
service.exchange(writer, edit, "append", block=data[:4])

service = Transfers(LocalRepository("journal"), path, quota=100)
position = service.exchange(writer, edit, "resume")["offset"]
print("resume", position)
service.exchange(writer, edit, "append", offset=position, block=data[position:])
print(service.exchange(writer, edit, "finish"))
reader = Grant("orchard", "rain", "read", writer.expires)
print(service.preview(reader, "orchard", "rain", 1))
PY
```

Expect `resume 4`, `{'offset': 9, 'revision': 1}` and `Rain 7 mm`.
If the journal already exists, start a fresh workspace. Continue with
[reviewing a correction](note-retry.md) before cleanup.

## Optional keyboard and offline exercise

In the same temporary environment use a compatible local Chromium with
its system libraries. Set `CHROMIUM` to its absolute executable path if
Playwright cannot find its own installed browser. The test loads a local
file in a temporary profile with networking disabled. It needs no server.

```sh
python -m pip install playwright==1.66.1
python -I "$checkout/ci/browser_notes.py"
```

Expect these two lines.

```text
Resumed at byte 4 and published revision 1
Revision 2 preserved, markup shown as text, stale draft discarded
```

The exercise follows Tab through **Observation**, **Revision you edited**
and **Queue and send**, then **Retry queue** and **Discard oldest draft**.
Shift+Tab returns to the send button. Enter submits. After the simulated
interruption, focus stays on the button and the form leaves its busy state. After a reload, **Retry queue**
resends only missing bytes. Check the named progress bar and status message
for completion. Two further offline drafts target revision 1. The first
succeeds and the second pauses. Review the displayed draft and comparison
before using **Discard oldest draft**. In your own form, save a copy of
edits you want to keep first. See the [integration contract](note-api.md).
Keyboard automation cannot establish screen reader usability.

## Finish

From the temporary directory return to the checkout. Inspect the printed
path and delete only that disposable directory when done. The browser
exercise removes its own journal and profile on normal exit.

```sh
deactivate
cd "$checkout"
printf '%s\n' "$work"
```
