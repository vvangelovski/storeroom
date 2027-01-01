# Resume or discard a draft

Use the [experiment setup](experiment.md) through installation only.
Run this in that temporary directory with the plain Python environment
active. Use a new directory for every bundle and one writer at a time.

## Find the last completed entry

An interrupted stream leaves earlier entries available. Inspect them
before retrying. This exercise simulates a restart by reopening the draft,
then discards the synthetic measurements.

```sh
python -I - <<'PY'
from io import BytesIO
from storeroom.core.bundles import Draft

draft = Draft.create("trial", "field")
draft.stage("rain.txt", BytesIO(b"2 0 4"))
again = Draft.resume("trial", "field")
print([item.name for item in again.manifest.entries])
again.abort()
try:
    Draft.resume("trial", "field")
except FileNotFoundError:
    print("closed")
PY
```

Expect `['rain.txt']` then `closed`. Resume checks completed files.
Restart an unfinished entry from byte zero. Abort closes the draft and
removes its recorded payloads. An aborted directory retains metadata.
Use [the cleanup steps](experiment.md#finish-safely) when done.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| FileExistsError | Creation reserves a fresh directory. Resume an intended draft or choose another path. |
| Conflict | Inspect the names before retrying. Use a new draft for a replacement. |
| ValueError | Check the [name rules and format](bundles.md). Add at least one entry before publishing. |
| LookupError | Check tenant, key, revision and entry spelling under the caller's access policy. |
| Lost publication reply | Try Snapshot.open with the original receipt first. If publication never happened, resume and compare the manifest receipt before publishing again. |
| Conflicting bundle states | Preserve every marker and payload. Do not retry abort or publish. [Check ownership and recovery steps](check-history.md#if-a-check-fails). |
| Unverified or missing payload | Stop using the copy. Preserve the directory for inspection and import a known good export to a fresh path with the trusted receipt. Never regenerate a receipt from suspect files. |
| Interrupted export or import | Discard partial output. Never publish an interrupted import as a draft. Repeat the full transfer to a fresh destination. |

After an abrupt exit, temporary files or unlisted payloads may remain.
Keep active stores intact. Only discard a whole abandoned directory
after checking ownership, backups and whether publication succeeded.
