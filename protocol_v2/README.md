# Historical settlement and current visibility • v2 phase one

Copy this directory into a clean checkout and run from its parent. The
suite uses Python 3.12+ with stdlib SQLite. No installation, peer files,
settings, network or service required. Run one command at a time.

~~~sh
python -S -m unittest discover -s protocol_v2 -t . -v
python -I -S protocol_v2/verify.py protocol_v2/export.json
~~~

To reconstruct this checkout's own fixture, run the generator and compare
the bytes with the committed file. The unit tests also compare in memory.

~~~sh
python -I -S protocol_v2/generate.py
git diff --exit-code HEAD -- protocol_v2/export.json
~~~

Development checks, if installed

~~~sh
ruff check protocol_v2
ruff format --check protocol_v2
mypy --strict protocol_v2
~~~

## What the receipt proves

EXPECTATIONS.md was committed before implementation. generate.py encodes
those predictions. verify.py imports neither the generator nor a project
library. It checks case membership, input vectors, exact field sets and
scalar types, duplicate keys and the size bound. It recomputes both
answers from receipt, ordered history, tip and artifact. Missing rows,
rewritten observations with matching forged labels and substituted
compensations must fail. Input order across cases is immaterial.

The first valid matching settlement proves historical publication. It
remains historical after reversal or a malformed suffix. Current visibility
needs the latest trusted tip and consistent evidence.

| Current | Cases | Reason |
| --- | --- | --- |
| active | live | Exact settled prefix at the tip and matching bytes represented by alpha |
| reversed | undone, removed | Matching terminal compensation, including after removal |
| unknown | rollback, unavailable, missing, absent | Incomplete evidence or no settlement |
| conflict | replaced, foreign, gap | Pin mismatch, foreign compensation or sequence gap |

Only absent has historical false. The evaluator treats contradictory
evidence as conflict even when freshness is unknown. A truncated history
and its equally stale tip can falsely appear active. No answer authorizes
writes, repair, release or compensation.

## Boundary evidence

The portable host in local.py models a single preauthorized operation.
It provisions independent artifact, append-only history and witness
SQLite files in a private temporary directory. The witness stores a
sequence, a digest of the ordered history and a busy flag. All cooperating
access serializes through BEGIN IMMEDIATE on that file. A durable busy
marker precedes effects. An interruption can strand the fixture blocked.
There is no automatic recovery or cross-file atomicity.

- Two disposable Python processes both observe active before a pipe barrier.
  Two parent threads read readiness only. A single compensation wins.
  The other process sees busy or the prior result. The test reopens the
  fixture and checks terminal visibility and exactly two history entries.
- Retry returns only the original receipt. It cannot append or recreate
  removed bytes. Restoring old bytes after compensation leaves reads blocked.
  Removing the compensation while retaining a higher witness tip also blocks.
- A same-height substitution can agree with a forged receipt and fool the
  projection. The unchanged witness digest rejects that history. A captured
  active status can also become stale before use. The guarded reader takes
  a fresh lock, rechecks evidence and only then returns pinned bytes.
- If the surrounding checkout provides storeroom.core, an optional test
  verifies its local origin and uses Document.publish, read and restore.
  A copied native revision remains readable as historical data. That copy
  cannot change the host's terminal decision. Without this library the one
  native test skips explicitly.

The fixture assumes trusted authorization, a fresh independent witness,
integrity of the source history and cooperative mutation. The digest is
not authentication. A coordinated rollback of all copies or a malicious
witness is outside the guarantee. The lock protects a local read, not
subsequent use elsewhere or bytes already delivered. No assertion about
distributed atomicity, production persistence, power loss or other hosts.

## Phase two • portable cross-replay

Run these commands from the parent of the copied directory. The first
command exercises the committed export and all mutations without outside
inputs. The optional second command accepts additional JSON files as data.

~~~sh
python -S -m protocol_v2.replay
python -S -m protocol_v2.replay flow.json ledger.json
python -S -m unittest discover -s protocol_v2 -t . -v
~~~

Both supplied files passed the unchanged verifier. The two peer files
were byte-identical. Their object key order differed from the local file.
All ten observations and both verdicts per case matched. Sorting cases by
name and encoding compact JSON with sorted object keys produced the same
SHA-256 for all three files.

~~~text
4e661c8e827e327487255a4eed17d5bb1ba39bd2bd1d40832b05ffa7360528fa
~~~

A separate prefix comparison recomputes labels from observations. The
frozen verifier binds the observations to the named cases and checks
types and fields. Reversing array order is a valid control. Each file
rejected 198 mutations, using the same patterns across files. The count
includes 14 changes for each of ten cases, four substitutions for each
of 13 history entries, and six additional attacks including compensation
omission with a rewritten tip, history swaps and escaped duplicate keys.

Two local SQLite controls failed before the phase-two fixes.

- A history entry with two kind keys could parse as the original settlement
  because the last value won. Its normalized digest still matched. History
  decoding now rejects duplicate keys before computing the digest.
- A NULL busy marker evaluated as false. The fixture now requires an
  explicit integer 0 or 1. The regression interrupts compensation and
  removes the marker. Reads, status and compensation retries all block.

These defects concerned the local fixture. No peer adapter was executed.
Agreement on projections cannot establish authentic history or fresh tips.
In particular, hiding a compensation and rolling back the trusted tip
together can imitate a live case. No projection authorizes any effect.
