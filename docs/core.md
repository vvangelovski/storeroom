# Using the Python core in the M95 bridge

The same django-storeroom distribution provides storeroom.core and the
existing Django application. Install from this checkout with
`python -m pip install .` or `python -m pip install '.[django]'`.
Both declare Django >=5.2,<7. The extra is additive and lets applications
record their Django requirement now. Existing extras and Python >=3.12
are unchanged. There is one namespace and one release cycle.

The core imports only standard library code and the package's pure helpers.
Use it without configuring settings, starting Django or opening storage.
A normal installation still installs Django. No dependency removal is
scheduled by this bridge.

## Small standalone example

A Fuzzweave caller can keep a synthetic input, a minimized case and a
restored copy in memory. Treat the bytes as data. The example runs from
the repository root with `python -m doctest docs/core.md`.

>>> from storeroom.core import Document, Conflict
>>> start = Document("lab", "Fuzzweave/case-7")
>>> first, number = start.publish(b"AA", request="seed", expected=0)
>>> second, number = first.publish(b"A", request="minimize", expected=1)
>>> current, number = second.restore(1, request="recover", expected=2)
>>> number, list(current.history()), current.read(number)
(3, [3, 2, 1], b'AA')
>>> replay, number = current.publish(b"AA", request="seed", expected=0)
>>> replay is current, number, start.head
(True, 1, 0)
>>> try:
...     current.publish(b"B", request="seed", expected=0)
... except Conflict:
...     print("request changed")
request changed

Keep the returned document. Each append produces a new immutable history.
A retry returns the prior number and keeps the supplied history unchanged.
The request binds the original expected head, bytes and restore source.
Even two source revisions with identical bytes have distinct identities.
The head starts at zero. Reads use positive revision numbers and raise
LookupError for unknown revisions. Invalid identifiers or expected heads
raise ValueError. Publish accepts immutable bytes. Reads and restores check
length and SHA-256 before returning content and raise core.Unverified on
mismatch. A digest only helps when the reference itself is trusted.

Use small artifacts. Append scans the request history and copies references.
Histories can branch from the same input. A tenant and key label a value.
They provide no access check or shared lock. Keep values separate by tenant
and key, authorize every operation including source access and retries,
and serialize updates in the host. There is no persistence, wire format,
scanner, quota, retention, recovery clearance or outbox delivery here.
For persistent Django documents continue using [the application API](application.md).

## Shared functions and compatibility

- `validate_upload` checks reservation identifiers, expected head and size,
  lowercase SHA-256 hex and metadata syntax. The Django adapter still checks
  transaction context first and resolves storage after validation.
- `matches_content(data, size=..., digest=...)` compares complete bytes
  against a trusted receipt. Streaming, end-of-file checks, read limits,
  object version selection and error mapping remain adapter responsibilities.
- `publication_key` is the same function as storeroom.outbox.publication_key.
  Retain the deployment namespace and receiver ledger across recovery.
- `core.evidence` exposes the existing storeroom.evidence module. Use a
  disposable snapshot for plan because it mutates the input and may raise
  after partial changes. Trusted evidence and authorization still come from
  outside the core. Follow [hold reconciliation](recovery.md).

Import core.Document explicitly to distinguish it from storeroom.models.Document.
Use core.Conflict and core.Unverified for the value API. Existing Django
exceptions remain at storeroom.documents. The app name, label, migration
paths, field classes, public Django call signatures and mandatory dependency
remain in place. No database or object conversion is required.

## Rollout and rollback

1. Keep the current dependency lock and backups. Test the bridge in a fresh
   environment and an upgraded one with the same provider extras. Confirm
   legacy field imports, command discovery, authorization, read integrity,
   async behavior and the [0011 rehearsal](upgrade-0011.md).
2. Keep Django as the persistence authority. Adopt pure helpers independently.
   Never substitute value histories for SQL transactions or recovery records.
3. Before release inspect wheel and source contents, including the existing
   MANIFEST.in experiment inclusion, and verify plain, django and legacy
   extras against supported Python and Django versions. Any future removal
   of mandatory Django needs separate approval and advance compatibility notice.
4. To roll back, first remove calls to new APIs, return manifests and locks to
   the prior requirements and restore the previous application build. Older
   builds may lack the django extra. Keep the current database schema and
   storage. Do not reverse migrations for this change.
