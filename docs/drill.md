# Interrupt a rainfall update

Learn what happens when the station saves a reading but the sender
never receives the reply. Practice restoring a damaged catalog and
spotting unfinished files without pointing any tool at your own data.

## Install a private copy

Use a POSIX shell at the checkout root with Python 3.12 or newer,
SQLite, venv, pip, a writable local temporary directory and permission
to start a child interpreter. Use one worker. Building needs setuptools
77.0.3 or newer from your package source or local wheel cache.
Django, browser tools, analytics and provider accounts are unnecessary.

Copy the package first to keep build products outside the checkout.
Keep the printed directory name for cleanup.

```sh
work=$(mktemp -d)
echo "$work"
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
```

Look for a successful django-storeroom installation. The package name
includes Django even when you use plain Python.

## Recover and count the readings

In that same shell run the following. The drill creates a temporary
repository, simulates a lost response after commit and repeats the exact
request. The station should have only one revision for that reading.

```sh
python -I - <<'PY'
from storeroom.core.faults import run_drill

report = run_drill()
print(*report.events, sep="\n")
print(report.revisions, "verified revisions")
print(report.orphan_files, "unreferenced files totaling", report.orphan_bytes, "bytes")
PY
```

Expect these lines.

```text
short write rejected
lost reply replayed
full disk rolled back
index restored
process exit recovered
busy and stale writers rejected
6 verified revisions
3 unreferenced files totaling 6 bytes
```

Three readings survive the fault sequence. Three more test repeated
reopens. The unreferenced files have no committed catalog row. Follow
[the operator checklist](drill-guide.md) before leaving this shell.

## Clean up

Each completed call removes its own synthetic store. In the same shell
check the path against the one printed at setup, then leave the environment.

```sh
pwd
deactivate
cd ..
```

Remove only that verified workspace in your file manager. If the parent
process was killed, a separate temporary store may remain. Leave unknown
directories alone.
