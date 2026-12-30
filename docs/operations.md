# Operating Storeroom

Follow [the tutorial](getting-started.md) first. Stop old writers and readers
before migrating through [the latest migration](alpha.md). Old readers do not enforce withdrawal.
The trusted Python API runs on the default database. Authorize each call
and derive tenant and actor in the application. Use private storage aliases.

## Exact versions and recovery

Install `python -m pip install '.[s3]'` and configure a django-storages S3
alias with bucket versioning enabled, no gzip and exclusive write access.
Add the alias to STOREROOM_VERSIONED_ALIASES before writing. A HEAD after
save captures the current version. Finalization verifies its content and
future reads request that version explicitly. Keep exclusive keys until
publication. An interrupted save before version capture can only adopt the
current matching bytes. Existing unversioned uploads remain unpinned.
A missing version fails closed. See [recovery](recovery.md).

## Move or restore a revision

Use storeroom.lifecycle.replicate(tenant, token, alias) to copy a verified
published snapshot to an independent backup alias. Keep its replica ID.
Use promote(tenant, token, replica_id) to verify the copy and repeat with
apply=True to switch the primary and preserve the previous location.
Promotion verifies under lock. Schedule large moves during quiet periods.
Keep the database backed up independently. Recovery requires its metadata.
Failed transfers may leave unreferenced objects. Neither operation deletes
the source. Test the destination by reading the pinned revision again.

## Retention

See [storage retention](transfers.md) for opt-in protection of a pinned version.

With USE_TZ enabled, retain(tenant, token, until) extends an aware minimum
retention time. hold(tenant, token, reference, actor) creates an independent
hold. release with the same arguments records the release actor. Use new
references for new holds. withdraw(tenant, token, actor) previews a logical
withdrawal. Apply with apply=True only after review. Withdrawn files become
unavailable to normal reads and downloads. Tokens identify upload UUIDs.
Holds prevent logical withdrawal. They do not enforce provider WORM,
physical erasure, retention on replicas or protection against administrators.
No operation deletes bytes. Preserve independent backups and provider policy.

## Integrations

- storeroom.contrib.rooms.publish(tenant, token, authorize=..., routes=...)
  joins publication, a Ledgerroom event and a Mailroom plan in one database
  transaction. Use it for every revision starting with one. Supply a pure
  routes(reference) factory. Keep document keys opaque. The reference
  contains document, revision and digest. open_reference(tenant, reference,
  authorize=...) checks the exact revision with fresh authorization.
- Include storeroom.contrib.backroom.StoreroomMixin before AdminSite.
  Override storeroom_tenant(request) to return a trusted tenant. The
  storeroom/uploads/ dashboard requires storeroom.view_upload. It is
  read-only and uses Django admin templates.
- Mount storeroom.contrib.frontroom.upload as a POST view with CSRF and
  authenticated middleware. Set STOREROOM_TENANT as for downloads and
  STOREROOM_UPLOAD_TARGET(request) to authorize and return (key, expected)
  consistently on retries. Send multipart file and request_id fields.
  Configure STOREROOM_MAX_BYTES (default 10 MiB) and enforce ingress limits.
  Validate content before exposing it. This is a Django view for Frontroom sites.
- storeroom.contrib.fieldroom.submit accepts tenant, key, request_id, expected,
  digest, size, content, storage and authorize(tenant, key, expected) as
  keyword arguments. Retain the request ID across reconnects. Refresh on
  conflict. Reconcile interrupted uploads before retrying with another ID.
  Device transport, offline persistence and native UX belong to the client.

APIs remain provisional. Server tests cover PostgreSQL, disk and RustFS.
The 16 MiB read test measures Python allocations on local disk only. Cloud
provider validation, native device testing and physical deletion are outside
the current evidence.
