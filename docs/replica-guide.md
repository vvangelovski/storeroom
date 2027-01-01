# Review retained copies

Use the active Python environment and temporary directory from
[Restore a rainfall report](restore-replica.md) after the restore step.
This exercise adds a source reading and an unused draft. The report
depends on the reading, so holding the report must protect both.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.content import ContentId
from storeroom.core.replicas import Replicas

vault = Replicas(Path("rain"))
report = ContentId.from_bytes(b"rain=12")
reading = vault.put(b"station 4,12")
draft = vault.put(b"draft")
vault.link(report, reading)
assert vault.reachable(()) == {report, reading}
print([(r.identity == draft, r.tier) for r in vault.preview_gc(())])
vault.release(report, "April review")
print(len(vault.preview_gc((report,))))
print(vault.read(draft))
PY
```

Expect the draft alone, then one candidate again because the explicit
root replaces the exercise hold. Reading the draft confirms no deletion.

```text
[(True, 'hot')]
1
b'draft'
```

Supply every current root and register every dependency before interpreting
a preview. An empty tuple counts only holds. External references, application
histories and Django holds are invisible here. Never use a preview as
deletion authority. Release a real hold only with the owner's approval.
Return to [cleanup](restore-replica.md#clean-up).

## Troubleshooting

* If creation reports an existing directory, reopen with Replicas or
  start the tutorial in a new temporary directory.
* A partial copy needs another copy call with the same identity and tier.
  An invalid checkpoint, corrupt destination or unexpected file requires
  investigation. Preserve the directory, compare against an independent
  receipt and restore into a fresh vault from verified bytes.
* If neither copy verifies, stop and recover from an independent backup.
  Check the catalog path and access permissions before diagnosing data loss.
* A missing root or hold raises KeyError. Check the exact identity and
  reason. Do not remove roots to make the check pass.

See the [API](replicas.md) for states, units and limitations.
