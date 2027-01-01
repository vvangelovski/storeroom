# Restore a rainfall report

Practice recovering a missing file from a verified second copy. Both
directories share one disk in this exercise. Losing the disk or the catalog
can lose both copies. Keep independent backups for real data.

Use plain Python 3.12 or newer with SQLite, pip and venv, a POSIX shell and a
private local filesystem with hard links. Use one process at a time.
No optional Django, browser, analytics or cloud setup is needed.

## Make a private workspace and start copying

From the checkout root, run this in one shell. Keep the printed path.
Building from a copy keeps installation files outside the checkout.
The four-byte budget simulates an interruption. Only a fully verified
file may serve reads.

```sh
work=$(mktemp -d)
echo "$work"
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -I - <<'PY'
from pathlib import Path
from storeroom.core.replicas import Replicas, placement

vault = Replicas.create(Path("rain"))
report = vault.put(b"rain=12")
vault.hold(report, "April review")
print(placement(31))
print(vault.estimate(report, 31, hot=25, archive=5))
print(vault.copy(report, "archive", limit=4))
print([(r.tier, r.state, r.size) for r in vault.inventory()])
PY
```

Look for these last lines. After 30 days the policy recommends an archive
copy. At five cents per decimal GB per month the seven bytes round up to
one cent in this illustrative estimate. No service is contacted.

```text
('hot', 'archive')
1
4
[('hot', 'verified', 7), ('archive', 'partial', 4)]
```

## Resume and restore

Stay in the same temporary directory and active environment. Rebuild
the expected identity from the known original for this exercise. In an
application save the receipt from put independently. Move the primary
aside only in this disposable exercise, after confirming both copies.

```sh
python -I - <<'PY'
from pathlib import Path
from storeroom.core.content import ContentId
from storeroom.core.replicas import Replicas

vault = Replicas(Path("rain"))
report = ContentId.from_bytes(b"rain=12")
print(vault.copy(report, "archive"))
assert [r.state for r in vault.inventory()] == ["verified", "verified"]
primary = Path("rain/hot") / report.digest
saved = Path("original")
assert not saved.exists()
primary.rename(saved)
print(vault.read(report))
print(vault.copy(report, "hot"))
assert primary.read_bytes() == saved.read_bytes()
print([r.state for r in vault.inventory()])
PY
```

Expect three remaining bytes copied, a read from the archive and seven
bytes restored. The comparison checks the new primary directly.

```text
3
b'rain=12'
7
['verified', 'verified']
```

Continue with [retention and troubleshooting](replica-guide.md) before
cleanup. For a second run use a fresh workspace.

## Clean up

In the same shell check that the path matches the printed workspace.
Leave the environment and discard only that temporary directory in your
file manager, including the saved original and exercise catalog.

```sh
pwd
deactivate
cd ..
```
