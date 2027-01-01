# Bundle API

Use `storeroom.core.bundles` on a private local filesystem with atomic
rename and one writer. See the [complete experiment](experiment.md)
and [restart and troubleshooting guide](bundle-guide.md). Authorize
paths, tenant and document access before calling. Keep directories
free of outside writers and symlinks. Tenant checks cannot enforce
filesystem access. Atomic visibility assumes normal local operation.
There is no power-loss durability guarantee.

## Entries and receipts

* `Entry(name, content, key=None, revision=None)` is immutable.
  Use unique flat names of 1–120 lowercase ASCII letters, digits,
  underscores, dots or hyphens. Begin with a letter or digit and avoid
  a final dot. Device stems con, prn, aux, nul, com0–9 and lpt0–9
  are reserved even with extensions. Names never become paths.
* `Manifest(tenant, entries=())` holds an ordered tuple of entries.
  Tenant and optional document key follow the [repository](repository.md)
  identifier rules. Supply key and positive revision together.
* `encode()` returns compact ASCII JSON bytes up to 1 MiB.
  `decode(raw)` accepts the exact version-one encoding
  `[1,tenant,rows]`. Each row is
  `[name,size,sha256,key,revision]` with two trailing nulls for streams.
  `manifest.receipt` is a ContentId with the encoded byte count and
  lowercase SHA-256 digest. It covers the order, pins and payload identities.
  It cannot establish authorship or prove a claimed source history.

## Write and reopen

| Call | Effect |
| --- | --- |
| Draft.create(root, tenant) | Create an empty draft under an existing parent. |
| draft.stage(name, source) | Copy from the current position through EOF in at most 64 KiB reads. Return the checkpointed Entry. |
| draft.pin(name, document, revision) | Verify and copy that same-tenant Document revision. Return its Entry. Later reads use the saved bytes even if the source becomes unavailable. |
| draft.manifest | Inspect completed entries. Save its receipt after the last addition. |
| Draft.resume(root, tenant) | Verify and reopen unfinished work at entry boundaries. |
| draft.abort() | Close permanently and attempt payload cleanup. |
| draft.publish() | Verify all entries and rename the nonempty draft manifest in one step. Return a read-only Snapshot. |
| Snapshot.open(root, tenant, receipt) | Check publication, manifest and every payload before returning a snapshot. |
| snapshot.read(name) | Verify again and return the entire entry as bytes. |
| snapshot.export(target) | Write manifest bytes then each payload in order, including repeated content. Use a fresh destination and discard it on error. |
| Snapshot.from_export(root, tenant, receipt, source) | Read exactly receipt.size manifest bytes, verify each declared payload and require EOF before publishing to a fresh directory. Return the snapshot. |

Use blocking binary streams. Callers close them. Staging and transfers
stream payloads, while document pins and reads need memory for complete
values. Each addition rewrites the manifest. Use small sets and budget
disk space for the full input. Bundle copies are independent of repository
reference counts and quarantine. Protect them separately.
