# Local check reference

These are checkout tools for small trusted fixtures. They are separate
from the installed Python API. Start with [the installation exercise](check-install.md).
A failed check exits with an error. No command authorizes release.

## Journal checks in ci/qualify.py

| Function | Inputs and result |
| --- | --- |
| `reference(edits)` | Supply a tuple of (request string, expected head, bytes or revision number) triples. Yields a revision number, `missing` or `conflict` paired with the oldest-first tuple of saved bytes after each edit. |
| `compare(path)` | Requires a new empty local store. Runs ten edits against the list model, reopening after every attempt. Raises AssertionError on a different receipt, exception outcome or history. |
| `rehearse(path)` | Requires that completed trace and a free sibling name ending in `-copy`. Copies the closed store, migrates 1 to 2 and back or 2 to 1 and back. On 3 it requires refusal of a downgrade. Checks bytes, restore retry and original version. |
| `boundaries(path)` | Uses the same trace and a private staging database. Checks a permitted preview, wrong tenant, document, operation and expiry at the exact deadline. |
| `budget(path)` | Requires a fresh wind history in schema 2. Returns two counts of repository payload reads, during eight appends and during one reload. |
| `matrix()` | Creates and cleans its own directory, runs the checks serially and prints results. Use this entry point for routine checks. |

The separate list algorithm covers valid request shapes, including
invalid restore targets. It uses no production transition or hashing
helpers. It cannot certify every input or establish independent authorship.
The original two layouts differ by an index. The third shares files
within a tenant and requires a separate new repository.

Each append currently verifies all earlier revisions. The budget permits
0 + 1 + … + 7 = 28 payload reads and another 8 on reload. Extra reads
fail the check. Fewer reads warrant checking integrity coverage.
This measures calls to the local reader, excluding SQLite queries,
cache effects and physical I/O. It exposes quadratic cumulative work.
Keep histories small.

## Distribution checks

`ci/check_archives.py` takes one wheel and one source tarball in that
order. It compares all package files with the checkout, checks selected
source tools and guides, and prints each SHA-256 digest and filename.
Use it only for small trusted builds. It reads files into memory.
Matching payloads do not establish provenance or validate every metadata
field. See [the build review](readiness.md) for the install checks.
