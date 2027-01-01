# Recover your first three local projects

Try one task or all three. Every command starts a new process. You can close the
terminal between steps if you save the printed directory and set the same shell
variable again. The apps and exercises here are **checkout only**. Installing
the published 0.1.0b2 wheel alone won't give you these modules.

Start at the root of a clean checkout containing these examples, in a POSIX
shell with Python 3.12+ as `python`, SQLite and `mktemp`. The archive needs
only Python. For the other two, activate an environment with Django 5.2 or
6.x already installed. No project installation, server or credentials needed.
Allow 100 MiB of local temporary space. Use only these synthetic fixtures,
one command at a time in a trusted private directory. The roles are fixed
examples of application policy. Anyone running the CLI can select a role.

## Bring back signed terms

Allow two minutes. Your freight customer agreed to pay in 30 days. A draft
changes that to 60. Recover the exact first revision while keeping both.
“Signed” is a label on fictional text. There is no signature validation.

```sh
desk=$(mktemp -d)
echo "$desk"
python -m examples.contract_desk "$desk" init
python -m examples.contract_desk "$desk" crash || test "$?" = 73
python -m examples.contract_desk "$desk" sign
python -m examples.contract_desk "$desk" sign
python -m examples.contract_desk "$desk" amend
python -m examples.contract_desk "$desk" viewer || test "$?" = 1
python -m examples.contract_desk "$desk" tamper
python -m examples.contract_desk "$desk" restore
python -m examples.contract_desk "$desk" check
```

Look for `contracts ready` and `stored before publication`. The process exits
73 after saving the file and SQL receipt. Both retries print `signed 1 held`.
If interrupted before the separate hold completes, repeat sign before doing
anything else. After `draft 2`, expect `viewer cannot restore` (exit 1).
The app checks the role before reading the source. A substituted storage
read changing 30 to 90 produces `altered read refused`. The original stays
intact. The clerk sees `reinstated 3` and
`CT42 signed draft signed | withdrawal blocked`. Check verifies the restore
source and previews withdrawal under a local hold. This exercises application
protection only. It cannot prevent direct changes to disk or SQL.

## Finish an interrupted inspection

Allow two minutes. Two teams photograph a gauge at pier 7. Both use the same
filename and request name. Each synthetic grayscale PGM image has a different
water shade and spans a 4 MiB part and a short tail.

```sh
field=$(mktemp -d)
echo "$field"
python -m examples.inspection "$field" init
python -m examples.inspection "$field" interrupt
python -m examples.inspection "$field" cross
python -m examples.inspection "$field" east
python -m examples.inspection "$field" east
python -m examples.inspection "$field" west
python -m examples.inspection "$field" check
```

After `inspection ready`, look for `east paused after 1 of 2`. West tries the
east upload and sees `west denied east status`. East checks the persisted
digest, deliberately retries part zero to verify duplicate handling and sends
the tail. Both east commands print `east revision 1`. West gets its own
revision 1. Expect `pier7 east 1 west 1 | both verified`. Check is a trusted
auditor comparing both complete images. If you stopped during staging,
repeat the team command. For missing or damaged stored bytes, preserve the
directory and investigate before retrying. Never force a new write over them.

## Repeat a cold-room experiment

Allow one minute. Three readings of 3, 5 and 4 degrees Celsius should average
4. Archive the CSV, result and a JSON record of method, revision numbers and
SHA-256 digests. The CLI keeps one immutable revision per item. The owner
of the files can still edit them directly.

```sh
lab=$(mktemp -d)
echo "$lab"
python -ES -m examples.experiment_archive "$lab" record
python -ES -m examples.experiment_archive "$lab" damage
python -ES -m examples.experiment_archive "$lab" restore
python -ES -m examples.experiment_archive "$lab" replay
```

Expect `cold17 recorded and backed up`, then `damaged probe refused`.
Damage changes 5 to 9 in a separate copy. Restore checks the closed local
backup and the restored directory, printing `verified restore`. Replay
recomputes the result from saved input and compares the provenance.
Look for `cold17 mean=4 C | provenance matched`. Repeat record or restore
after interruption. Existing destinations must verify. Keep any failed copies
for inspection. These same-disk copies cannot protect against disk loss.

## Get unstuck or reset

- Missing examples usually means the shell is outside the checkout. Return
  to the directory containing `pyproject.toml`. For missing Django, check
  the active interpreter. Only the archive uses `-ES` to skip site packages.
- Missing tables, revisions or parts usually mean a skipped step or a
  different directory. Check the printed path. Run cross before finishing
  east. Run viewer after sign. Check the exact refusal messages as well
  as exit codes.
- Existing directory on init or damage means that step already started.
  For a safe reset rerun the entire block starting with a new `mktemp`.
  This leaves every previous run untouched. Never point a lab at real data.
- For unexpected verification errors stop using that copy. Keep the original,
  backup and failed copy separate. See [private recovery](private-restore.md)
  for a longer Django rehearsal.
