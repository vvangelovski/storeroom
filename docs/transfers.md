# Transfer and retention guide

Stop old processes and migrate through [the latest migration](alpha.md).
Existing uploads keep blank filename and author, generic content type
and no confirmed lock. The new fields belong to revision.upload.
Pass filename, content_type and author to documents.reserve. These values
participate in replay checks. Author is a trusted application identifier.
Never infer identity or content type from client headers. Filename is a
display name only. Downloads default to binary attachments. Add verified
types to STOREROOM_DOWNLOAD_TYPES to opt into other response types.

## Direct upload experiment

Run sh servers.sh with Podman and the [server dependencies](https://github.com/vvangelovski/storeroom/blob/main/README.md#tests).
[Transfer tests](https://github.com/vvangelovski/storeroom/blob/main/tests/test_transfer.py) use a disposable versioned RustFS
bucket, PostgreSQL 16 and django-storages 1.14.6. The client sends a single
PUT to a signed URL. A wrong digest fails adoption. A correct upload can be
selected by version even after another PUT changes the current version.

A 16 MiB local trial measured 0.170 s for signing plus PUT, 0.068 s from
PUT completion through checksum inspection, adoption and publication,
and 0.003 s for a 64 KiB pinned range. These are individual observations,
not capacity estimates. HEAD with checksum mode did not return a matching
full-object SHA-256 for that PUT. Always re-read for verification. No
ETag or multipart checksum shortcut. No AWS service was used.

## Application sequence

1. Authorize the user, require an expected SHA-256 hex digest, enforce a
   size ceiling and reserve using a versioned alias. Keep bucket and object
   selection on the server. Configure the alias as in [operations](operations.md).
2. Call direct.put_url(tenant, token, authorize=policy, seconds=300) outside
   transactions. The policy receives document and upload and must return
   True. The URL is a bearer credential lasting 1 to 900 seconds. Never log
   it. Upload exactly the declared length. A browser needs bucket CORS
   configured for the origin and PUT, exposing x-amz-version-id.
3. Call direct.adopt(tenant, token, authorize=policy, version=version_id)
   outside transactions. If the client lost its reply, omitting version
   selects the current version of the reserved key. The server reads the
   selected version and checks digest and length. Reuse the same token for
   a retry. Adoption cannot publish. Cancellations cannot revoke an issued
   URL, so restrict expiry and review orphan versions separately.
4. Call documents.finalize(tenant, token, authorize=policy) in the business
   transaction. It verifies again, checks authorization and advances the
   expected head. The application still owns content validation. Direct
   PUT avoids proxying the upload through Django. Verification still uses
   storage bandwidth. Resumable multipart upload is outside this API.

## Downloads and providers

GET supports one byte range including suffixes. Invalid, unsatisfiable or
multiple ranges return 416. If-Range falls back to a full response. Full
downloads and ordinary ranges verify the entire snapshot before delivery.
For trusted immutable versions only, opt storage aliases into
STOREROOM_PINNED_RANGES. That mode streams just the requested range after
checking the version and bounds. It trusts storage for the returned bytes
and does not recompute the full digest. Reauthorization applies either way.
Use synchronous streaming under WSGI for the bounded-memory path.

Ordinary Django Storage aliases require no extra methods. Version-aware
implementations supply latest(name) and read(name, version) returning a
context manager. Map aliases to factories accepting a Django Storage
instance in STOREROOM_PROVIDERS. Keep provider mappings stable for existing
pins. Optional methods are presign(name, size, seconds), range_read(name,
version, start, end), retention(name, version) and protect(name, version,
until). versions.capabilities(alias) reports methods, not bucket permissions.
Only the S3 adapter depends on private django-storages name normalization.

## Enforced retention

Enable Object Lock on a private versioned bucket and provision permissions.
Use lifecycle.enforce(tenant, token, until) to preview current provider
retention. With explicit apply=True the function sets or extends COMPLIANCE
retention, reads it back on that version, then records the confirmed time.
Use a future aware UTC datetime at whole-second precision. A compliance
lock may be irreversible until expiry. The test uses a disposable bucket
and confirms that deleting that version is refused. Never run a lock trial
against production data.

Run outside application transactions. Provider writes cannot roll back
with SQL. If the provider or database reply is lost, repeat the same
operation to reconcile. No confirmation means no new local lock claim.
The local record blocks withdrawal and primary replacement through expiry.
Replicas, application holds and older unversioned uploads do not acquire
a provider lock. This is a retention mechanism, not a compliance certification.

## Retry after a placement change

Direct adoption and native completion refer to the original reservation
alias and key. Retry while the original object is primary. A different
alias, a different key on the same alias, or conflicting recorded versions
at that location can raise Conflict even if both copies have identical bytes
and matching version strings. Check the authorized published revision and
the original transfer records before acting. A promoted replica's version
is not a receipt for the original upload. No historical transfer identity
is inferred or backfilled.
