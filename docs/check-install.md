# Check a local installation

For the [published beta](index.md#install-the-public-beta), use PyPI. This exercise checks a source checkout. Its release message applies only to that local build.

Before trusting a fresh install with a field journal, try a correction,
a delayed retry and a restore in a disposable store. Start with
[one packing list](local-note.md) if revision numbers are new to you.

## Install plain Python in a temporary directory

Use a POSIX shell at the root of a trusted checkout. You need Python
3.12 or newer with SQLite, venv and pip, access to setuptools 77.0.3
or newer (a local wheel directory works), a writable private temporary
directory and permission to launch child interpreters. No Django,
browser, analytics package or account is required. Run one step at a time
and stop on errors. Keep the same shell.

```sh
checkout=$PWD
work=$(mktemp -d)
echo "$work"
mkdir "$work/source"
cp -R storeroom pyproject.toml LICENSE README.md "$work/source/"
cd "$work"
python -m venv env
. env/bin/activate
python -m pip install ./source
python -m pip check
```

Look for a successful install and `No broken requirements found.`
The copy keeps build files out of the checkout. The next commands use
isolated Python so an import from the working directory cannot mask a
missing package.

## Compare the journal with a simple list

From the temporary directory, run the checker from the same checkout.

```sh
python -I "$checkout/ci/qualify.py"
```

Expect the following lines.

```text
schema 1 trace, migration and grants passed
schema 2 trace, migration and grants passed
payload reads 28 8
schema 3 trace, migration and grants passed
Local checks passed. Release held. Providers unverified.
```

The first reading is 7 mm. A correction changes it to 8 mm. Retrying
the first request must leave the correction in place. Restoring the first
reading adds a third revision. The checker compares every outcome and
the entire saved history, including an empty fourth reading. It also
tries an expired grant and three grants with the wrong scope. See the
[check reference](check-reference.md) for the read counts and schema limits.

## Replay the lessons

Still in the temporary directory, run only scripts and Markdown you
trust. These commands execute Python examples in fresh processes.

```sh
python -I "$checkout/ci/tutorial.py" --standalone
python -I "$checkout/ci/local_note.py"
```

Look for `[3, 2, 1] b'tea' retry 2` and the final two lines
`1 4 3 6` and `2 5 3 6`. These last lines show that another successful
cycle added a revision without increasing the count of leftover files.
See [recovery practice](drill.md) and [diagnosing a mismatch](readiness.md).

## Clean up

The checker removes its temporary stores on normal exit. In the same
shell, verify that the printed path matches the directory from setup.

```sh
pwd
deactivate
cd "$checkout"
```

Remove only that verified temporary directory using your file manager.
Keep a failing build and its output separately for investigation.
