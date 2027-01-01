# Local repository API

After [installing plain Python Storeroom](local-note.md), import
`Repository` and `LocalRepository` from `storeroom.core.repository`.
The first is a structural typing protocol for three operations. Each
uses an exact tenant and key pair. Authorize every call in the application,
including retries and access to old revisions.

| Operation | Return value and effect |
| --- | --- |
| `load(tenant, key)` | An immutable [Document](core.md) snapshot, empty at head zero for an unknown pair. Reload to see later changes. |
| `publish(tenant, key, data, *, request, expected)` | Assigned integer revision for immutable bytes. |
| `restore(tenant, key, number, *, request, expected)` | Assigned integer revision for a verified copy of a positive revision number. |

Use nonblank UTF-8 strings of at most 128 characters without NUL for
tenant, key and request. Expected is a nonnegative integer. The request
is unique within a history and binds the previous head, bytes and restore
source. Exact retries return the original number even after later edits.
Changed intent or stale head raises `storeroom.core.Conflict`. Unknown
sources raise LookupError. Invalid inputs can raise ValueError or TypeError.

## Local files and transactions

* `LocalRepository.create(root)` creates a new private directory under an
  existing trusted parent at schema two by default and returns the repository.
  `LocalRepository(root)` opens an existing store. Use a local disk with SQLite
  locking and restrict the directory to the application account.
* Each operation closes its connection. Writes reserve the SQLite writer
  before checking history. For new bytes they exclusively create a randomly named file under
  files, sync it and commit its metadata in index.sqlite3. SQL commit makes
  the revision visible. Labels never become path components. The directory
  is synced on POSIX. Process interruption can leave unused files.
* Reads and edits load and verify the full history for that pair. Missing
  snapshots or mismatched size or SHA-256 raise `storeroom.core.Unverified`.
  Trust the index and filesystem. This detects accidental content changes
  only. There is no protection against a local writer changing both.
* `version` reads the schema number. `migrate(target)` switches transactionally
  between 1 and 2, returning None. Unknown database identity or version
  raises `SchemaError`. OS and SQLite errors propagate.
  See [recovery and rollback](local-guide.md).

Use small histories that fit in memory. There is no network filesystem,
power loss or multi-host qualification. This independent store shares no
tables with [optional Django uploads](getting-started.md).

## Shared content

Use `LocalRepository.create(root, deduplicate=True)` for a new schema
three store. Reopen with `LocalRepository(root)`. There is no in-place
conversion or downgrade between shared and unshared formats. Older readers
reject version three. Keep the default for compatibility with them.

Import `ContentId` from `storeroom.core.content`. The immutable identity
contains a nonnegative integer `size` and a 64-character lowercase SHA-256
hex `digest`. Use `ContentId(size, digest)` for a trusted receipt,
`ContentId.from_bytes(data)` for immutable bytes or
`ContentId.from_stream(stream, chunk_size=65536)` for a blocking binary
reader. The latter consumes from the current position through EOF, leaves
the stream open and requests at most the positive integer chunk size per
read. Read errors propagate. Text or non-byte chunks raise TypeError.
No encoding or newline conversion occurs. Publishing still requires bytes.

A shared store maps each tenant and identity to one active file. Publication
checks file contents before committing a reference. Matching content in
another tenant gets a separate file. Identical bytes have the same digest
across tenants. Keep receipts private and authorize tenant-wide operations
separately because counts reveal reuse across keys.

| LocalRepository method for schema three | Result |
| --- | --- |
| `references(tenant, identity)` | Number of committed revisions, including restores, old revisions and quarantined references. Zero for unknown content. |
| `verify(tenant, identity)` | Stream and check one active file. Returns None. |
| `quarantine(tenant, identity)` | Persist a block on reads and reuse, even if the file is missing. Safe to repeat. Returns None. |
| `repair(tenant, identity, data)` | Require quarantine and matching immutable bytes. Verify a fresh file and switch all references in one transaction. Returns None. |

These methods require schema three or raise SchemaError. Except for counts,
unknown identities raise LookupError. Unverified signals a failed check or
incorrect quarantine state. Detection alone leaves the store unchanged.
Do not interpret a count as permission to delete. Retired files and files
left by interrupted writes consume space. See [the walkthrough](deduplication.md)
and [repair procedure](blob-recovery.md).
