# Note transfer API

Use `storeroom.core.transfers` with a [repository](repository.md) for
small, private edits. The [runnable journal](browser-notes.md) uses plain
Python. Frontroom or any other host can supply a transport. The optional
[Django file widget](transfers.md) retains its separate protocol.

## Trusted Python side

Create `Transfers(repository, path, quota=bytes, sessions=16)` with a
private SQLite path separate from the repository database. Use the same
pair and limits across restarts. Serialize access. Each append rewrites
a small staged value. The repository loads history into memory.

Authenticate the user and check document ownership and permission before
creating `Grant(tenant, key, action, expires)` in trusted code. Use
`"upload"` for all staging operations or `"read"` for the whole revision
history. Expiry is an exclusive Unix second. An optional `clock` callable
on Transfers supplies seconds for tests. This is application context.
Anyone able to construct a grant can assert permission. Never accept one
from a browser. Recheck access on every call.

Construct `Upload(tenant, key, request, expected, size, digest)`. Bind
tenant and key on the server. Use a unique request string, the edited
head number (zero for a new journal), exact byte count and lowercase
SHA-256 hex. Call `service.exchange(grant, upload, operation, **options)`.

| Operation | Options and effect | Result |
| --- | --- | --- |
| resume | Reserve or reopen the unchanged intent | offset in bytes, plus revision if published |
| append | Supply keyword offset and nonempty block of bytes | next offset |
| finish | Verify the complete receipt and publish against the edited head | offset and revision |
| discard | Release an unfinished draft | empty dictionary |

Resume after interruption. A lost commit reply can leave staging open.
Finish again with the same intent to recover the repository receipt.
Discard never reverses a commit. Keep completed receipts and repository
backups paired. The quota counts full declared sizes of open transfers
per tenant, even before the first byte. Session count also bounds empty
drafts. Published history, retained receipts and SQLite overhead need
separate disk limits. There is no automatic expiration or secure erasure
of drafts.

`preview(grant, tenant, key, number)` returns verified UTF-8 text up to
4096 bytes with only tab and newline allowed as controls.
`compare(grant, tenant, key, before, after)` returns a unified line diff.
Render both with textContent. Never insert them as HTML or executable URLs.

## Optional browser side

Load the packaged `static/storeroom/notes.js` as a classic script in a
secure context with Web Crypto. The complete form and local transport
are in `ci/browser_notes.py` in the checkout. Call
`storeroomNotes(form, storage, key, send, chunk = 1024)` once. Provide
named fields note and base (number), submit buttons with values queue,
retry and discard, a labelled progress element, a status region and a pre
element. The returned function displays plain comparison text.

Use a separate localStorage key for each account, tenant and document.
Allow one tab per key. Only use non-sensitive drafts on a trusted device.
Scripts on the origin can read or change the queue. Resolve drafts and
remove the account's queue on logout. Browser eviction can lose unsent
edits. The queue holds up to 16 notes of 4096 UTF-8 bytes each. Retry
is explicit, in insertion order. No background worker runs.

The asynchronous send function receives intent (request, expected, size,
digest) and operation. Append also supplies offset and block as an array
of byte values. Validate types, body length and allowed fields before
conversion. Apply authentication, request forgery protection and transport
limits in a network host. Return the exchange dictionary. Map Conflict to
`{"error":"conflict"}`, permission, quota, integrity or validation refusal
to `{"error":"refused"}`. An authorized discard of a missing draft may
return an empty object. Reject the promise on connection loss.

Listen on the form for bubbling `storeroom-progress` events. Detail has
state and, when available, offset, size and revision. Sending counts
acknowledged bytes. Published confirms a receipt. A full bar alone cannot
confirm publication. See [retry and conflict handling](note-retry.md).
