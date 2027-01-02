# Review a local build

The [public beta](changelog.md) is available on PyPI. These checks apply to new local builds. A passing [installation exercise](check-install.md)
covers a disposable journal. Keep the package digests and record the
interpreter, operating system, checks, skips and unresolved risks beside
them. The version alone cannot distinguish builds.

## Check the files you intend to install

Use a POSIX shell at the root of the same trusted checkout with Python
3.12+, venv, pip, Git, tar, build and Twine available. Building needs
setuptools 77.0.3 or later. Use a configured local wheel directory for
offline work. Start with a new directory. Inspect local changes first.
The copy includes tracked and non-ignored untracked files, so proceed
only from a checkout containing reviewed project files. Stop on any error.

```sh
checkout=$PWD
work=$(mktemp -d)
echo "$work"
mkdir "$work/tree"
git ls-files -co --exclude-standard -z >"$work/paths"
tar --null -T "$work/paths" -cf "$work/source.tar"
tar -xf "$work/source.tar" -C "$work/tree"
cd "$work/tree"
python -m build --outdir "$work/packages"
cd "$checkout"
python -m twine check --strict "$work"/packages/*
python -I ci/check_archives.py "$work"/packages/*.whl "$work"/packages/*.tar.gz
```

Expect two Twine passes and two digest lines, one for each format.
The wheel is built from the source distribution. A missing JavaScript
file or migration should stop the comparison. See [check details](check-reference.md).

In the same shell at the checkout root, test each package in a separate
environment to avoid accidentally using a previous install.

```sh
(
  set -e
  for pkg in "$work"/packages/*.whl "$work"/packages/*.tar.gz; do
    envdir="$work/env-${pkg##*.}"
    python -m venv "$envdir"
    p="$envdir/bin/python"
    "$p" -m pip install "$pkg"
    "$p" -m pip check
    "$p" -I ci/qualify.py
    "$p" -I ci/tutorial.py --standalone
    "$p" -I ci/local_note.py
  done
)
```

Each run should report no broken requirements and match the
[installation results](check-install.md). Keep your notes outside the
printed workspace. After checking that path, remove only that temporary
directory with your file manager. Do not overwrite an existing distribution.

## What the evidence supports

| Area | Local observation | What remains open |
| --- | --- | --- |
| Plain Python | The same ten edits and both migration directions were checked on Python 3.12, 3.13 and 3.14. Sharing refuses downgrade. | Only synthetic histories and the current schema constructors. Separate review of historical data and other platforms is needed. |
| Security | Grant checks deny another farm, another document, the wrong operation and an expired reader. The browser renders markup as text. | The host issues grants. Repository labels alone provide no authorization. Trust the storage directory and protect receipts separately. No independent audit. |
| Accessibility | Offline Chromium checked keyboard order, focus after interruption, status, progress and conflict handling. | Follow the [optional journal exercise](browser-notes.md). Have users check visible focus, announcements, zoom and recovery with assistive technology before signoff. |
| Performance | Eight appends used 28 payload reads, then eight on reload. | No latency target, production workload, long run, simultaneous workers or memory leak conclusion. |
| Optional integrations | The Django regression suite exercises SQLite. DuckDB checks use synthetic local exports. | Separate [Django](getting-started.md) and [analytics](query.md) setup. Server database, RustFS and optional attachment coverage remain open. |
| Providers | Offline fixtures check permission isolation, identity rejection, interrupted writes and exact generation receipts. | [AWS S3 and Google Cloud Storage](providers.md#live-results) passed single-object checks. Full recovery and the other live providers remain open. |

## Review the safety gates

The AWS and Google authentication actions are pinned. Both manual
jobs require separate protected environments and explicit scope review.
Keep scope review unset and writes off until live authorization.
A successful mock is never permission to dispatch. The
[provider guide](providers.md) explains how to reject a changed inventory
and when operator cleanup is required. Never infer that live
objects disappeared from a lifecycle rule.

Hold distribution pending ownership and version checks, review of
[optional Django compatibility](changelog.md), source archive contents
including experiments, hosted documentation, independent review and
[operational qualification](qualification.md). No human, scaled or live
signoff follows from these checks.

## Troubleshooting

* **Unexpected archive or duplicate names** — use a fresh output directory,
  inspect the file list and compare the build inputs with the checkout.
* **Missing build tool or dependency** — verify the active interpreter and
  local wheel cache. The plain Python installation exercise needs fewer tools.
* **Trace, grant or migration failure** — stop rollout. Record the schema and
  failing request, preserve the original and follow [rollback guidance](local-guide.md).
* **Read count changed** — inspect repeated loads and validation coverage
  before revising a budget. A faster run cannot excuse missing verification.
* **Keyboard or status failure** — check the installed browser, labels and
  focus after retry. Preserve the draft until its revision is confirmed.
