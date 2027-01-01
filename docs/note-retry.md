# Review a correction and recover a paused queue

After the [Python journal exercise](browser-notes.md), stay in its
activated temporary directory. A colleague corrected the gauge reading.
Compare the two saved observations before deciding how to merge your draft.

```sh
python -I - <<'PY'
from pathlib import Path
from time import time
from storeroom.core.repository import LocalRepository
from storeroom.core.transfers import Grant, Transfers

repo = LocalRepository("journal")
repo.publish("orchard", "rain", b"Rain 8 mm", request="correction", expected=1)
service = Transfers(repo, Path("drafts.sqlite"), quota=100)
read = Grant("orchard", "rain", "read", int(time()) + 60)
print(service.compare(read, "orchard", "rain", 1, 2))
PY
```

Look for `-Rain 7 mm` and `+Rain 8 mm`. The minus line is the old value.
An empty comparison means identical text. Return to the
[tutorial for cleanup](browser-notes.md#finish).

## Troubleshooting

* **Paused** — check storage permissions and free space. Reconnect and use
  Retry queue. Repeatedly choosing Queue and send creates additional drafts.
  After a lost finish response, retry first to recover the original receipt.
* **Conflict** — preserve the draft separately. Compare the saved base and
  current head. Discard the stale draft only after review, enter the merged
  observation with the new base and queue it once. Discard releases an open
  reservation and cannot undo publication.
* **Refused** — ask the application to recheck authorization and issue a
  fresh grant. Check reserved bytes and open sessions across all journals
  for the tenant. Expiry alone leaves a reservation open. Resume or discard
  with renewed permission and the original metadata.
* **Unverified** — check the original bytes and SHA-256. Discard damaged
  staging and start again with a fresh request. Avoid changing the original
  identifier's meaning.
* **No preview** — keep binary, control-rich or oversized content out of
  the page. Use a separately authorized download workflow.
* **Browser launch failed** — verify the executable, fonts and system
  libraries. If storage on local files is blocked, use a disposable profile
  that supports it. Keep normal browser protections in place.
