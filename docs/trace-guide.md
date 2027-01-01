# Restrict access to a trace

Use the active plain Python environment and files from [Trace a rainfall report](trace.md)
before cleanup. Stay in the temporary directory. Suppose a reviewer may
inspect the report but has no permission to see the gauge readings.
Check that requesting the full history fails.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.content import ContentId
from storeroom.core.lineage import Collection, Pin

size, digest = Path("weekly.pin").read_text(encoding="ascii").split()
root = Pin("weekly", ContentId(int(size), digest))
allowed = {"weekly": (Path("weekly.json").read_bytes(), Path("weekly"))}
review = Collection("field", allowed)
try:
    review.trace(root)
except LookupError as error:
    print(error)
else:
    raise AssertionError("Unexpected access")
PY
```

Expect `Run unavailable`. No partial trace is returned. The collection
never searches adjacent directories. If approval changes, build a new
collection from the newly authorized records. Return to the tutorial's
[cleanup](trace.md#finish-safely) when done. This check creates no files.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Run unavailable | Check the authenticated tenant and permission for each ancestor privately. Keep missing and denied responses identical for readers. |
| Invalid or noncanonical run | Restore the original bytes. Pretty printing, extra newlines and changing field order invalidate the format. |
| Run receipt mismatch or bundle content mismatch | Stop. Preserve the suspect copy and compare with a separately protected pin and backup. Never regenerate the trusted pin from suspect files. |
| Cyclic ancestry or duplicate parent | Give each distinct run a unique name. Build from verified inputs toward the result, once per parent. |
| Replay differs | Compare script bytes, interpreter version, dependency versions, seed, settings, parent pins and output entry order. Keep the first result for comparison. |
| FileExistsError or missing files | Check the working directory. Repeat the tutorial in fresh scratch without overwriting prior evidence. |

Keep paths and records on the trusted side of the application. Do not
send a raw child manifest to a restricted reader since it names parents.
Never run code supplied by a bundle. Review the local calculation separately.
