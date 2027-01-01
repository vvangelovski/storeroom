# Check an interrupted trial offline

Suppose a write timed out. A receipt names one version, but someone
might have created another. Try comparing the two records before deciding
what to investigate. This exercise needs a source checkout and Python
3.12 or newer. Leave all approvals unset. It uses no SDK or account.

## Compare one S3 version

Run this from the checkout root. The temporary directory disappears on
exit. The two files agree by construction for the first check. The second
check adds an unexpected version.

```sh
python -S - <<'PY'
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path

prefix = "storeroom-trial/" + "a" * 32
key = prefix + "/storeroom/" + "b" * 32
data = ("qualification " + key).encode()
row = dict(bucket="storeroom-test-aws2027abc", key=key, version="v1",
           size=len(data), sha256=hashlib.sha256(data).hexdigest(),
           status="pending-operator")
listing = dict(owner="512567336087", versions=[row], markers=[], uploads=[])
with tempfile.TemporaryDirectory() as root:
    manifest, inventory = Path(root)/"receipt", Path(root)/"inventory"
    manifest.write_text(json.dumps(row))
    command = [sys.executable, "-S", "-m", "ci.aws", "verify",
               prefix, manifest, inventory]
    inventory.write_text(json.dumps(listing))
    subprocess.run(command, check=True)
    listing["versions"].append(dict(row, version="v2"))
    inventory.write_text(json.dumps(listing))
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 1 or "Stopped." not in result.stderr:
        raise RuntimeError("Unexpected comparison result")
    print("extra version refused")
PY
```

Expect these lines.

```text
pending-operator
extra version refused
```

The first result leaves cleanup pending. The second means the receipt
cannot account for everything. Neither comparison changes storage.
For Google generations, try the [Google rehearsal](providers.md#rehearse-offline).

## Investigate a mismatch

* Keep the original run ID, attempt, prefix and receipts. A null version
  or generation means the response is missing. Freeze writers and stop.
  Repeating a trial could create another object.
* Use independent owner evidence and a complete inventory. For S3, supply
  the owner string, every version in the receipt format above with size
  and digest measured from its bytes, every delete marker and every
  multipart upload. Reject partial pages. Never copy a receipt into an
  actual inventory. Duplicate JSON keys also stop the comparison.
* If the files match, the operator still needs creation audit evidence,
  current inventory, matching ETag and separate authorization. A local
  comparison cannot establish ownership, freshness or safe deletion.
  Review the [provider gates](providers.md) with the owner.
