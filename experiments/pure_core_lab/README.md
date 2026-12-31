# ADR • Extract pure behavior incrementally within django-storeroom

Study only, M95 b3ee144. **Proceed with additive design. Keep Django mandatory
in the first compatible release. Defer dependency removal.** One repository,
one django-storeroom wheel and source distribution per release, one storeroom
namespace and version. A caller could use storeroom.core without configuring
Django in the bridge release. A plain installation would still pull Django.
Getting a dependency-free installation later requires a deliberate packaging
break. There is no reason to move the Django app or its migration graph.

## What was measured

[Inventory](inventory.txt) records source paths, public function and method
signatures, classes, field constructors, import locations, command classes,
migration edges and assets. The AST labels imports directly in the module
body as top and other imports as nested. Decorator behavior, implicit
re-exports, dynamic settings paths and runtime-generated methods need
separate review. The runtime comparison checks named public Python functions
found in api, documents, fields, models, workers and outbox plus SQLite
schema entries whose names match storeroom_%. It excludes autoindexes with
other names and does not prove complete ABI or serialization compatibility.

| Boundary | Current behavior and decision |
|---|---|
| Move unchanged or leave as pure leaves | Root __init__ is empty. outbox.publication_key validates deployment, tenant, event type and token. evidence contains typed records, deterministic encoding and additive hold planning on a disposable snapshot. Preserve their legacy paths. Pure input validation from documents.reserve can be factored out. |
| Introduce interfaces | Artifacts and Policy in core.py specify the tested subset. Separate immutable intent and verified snapshot logic from reservation persistence, object IO, version pinning, clocks, policy and transaction ownership. Keep Django exception types at adapter boundaries. Stage.put/read/discard and VersionProvider.latest/read are useful starting shapes. stage.Directory uses filesystem primitives including O_DIRECTORY. Test portability before reuse. |
| Keep Django app and ORM | StoreroomConfig.name and inferred label storeroom, BigAutoField. Document, Upload, Revision, Replica, Hold, Part, Quota, Event, Move, RecoveryClearance and PendingCopy stay in models. Document.open/publish import services lazily. history excludes withdrawn uploads and orders newest first. No app ready hook needed. |
| Keep coordinated writes | api, documents, direct, native, multipart, moves, lifecycle, policies, maintenance, protection, recovery and workers use SQL state, settings, locking, storage or authorization. api wraps apublish with asgiref.sync_to_async at import. chunks bridges reads asynchronously. Never import these from core. |
| Keep host integrations | fields.DocumentField.pre_save enforces tenant, its deconstruct preserves nondefault tenant_field. DocumentCollectionField connects m2m_changed on class construction for pre_add. Preserve through models and signal registration. DocumentSelect, empty form querysets, scope_form and DocumentAdminMixin enforce explicit scoping. No automatic admin registration assumed. |
| Keep request layer | urls registers storeroom:download. downloads uses signed, actor-bound requests, tenant resolver and permission policy. ui applies non-atomic request handling, cache, CSRF and method decorators. Keep templates/storeroom/{files,history,operations}.html and static/storeroom/files.js under app discovery. |
| Optional integrations | contrib.rest imports DRF eagerly and declares serializer fields. backroom, fieldroom and frontroom depend on Django workflows. rooms resolves Ledgerroom and Mailroom at call time. versions resolves settings and optional storages/Azure imports inside methods. Keep S3, Azure, GCS, attachments, version support, stage settings and import_string factories optional. No SlateDB dependency. |
| Operational contracts | Preserve command paths storeroom, storeroom_import, storeroom_maintenance, storeroom_move and storeroom_worker. Discovery tested, execution not implied. Preserve dotted policy, provider, stage and event-handler paths. Keep recovery clearance before dispatch and SQL hold reconciliation separate from pure evidence projection. |

The migration chain runs linearly from 0001_initial through 0011_pending_copy.
See inventory.txt for every dependency. Preserve storeroom.document, upload,
revision and replica relationships, table names, migration names and the
reverse receipt guard. examples/contracts/migrations/0001_initial.py imports
storeroom.fields.DocumentField and DocumentCollectionField. Keep those
classes importable indefinitely, including on fresh databases. Leave
storeroom.apps.StoreroomConfig and existing INSTALLED_APPS entries valid.
Moving models under another Django app would introduce avoidable registry,
content-type, permission and migration risks.

## Installation decision

Current metadata requires Python >=3.12 and Django >=5.2,<7. The private
copies model these direct requirements. No resolver or wheel was available.

| Install request | Current | Bridge proposal | Later breaking proposal |
|---|---|---|---|
| django-storeroom | Django | Django | stdlib core only |
| django-storeroom[django] | undeclared extra | Django, same bounds | Django, same bounds |
| [s3], [azure], [gcs] | base plus corresponding django-storages extra | unchanged | explicitly include Django plus original provider requirement |
| [rest], [attachments] | base plus DRF or django-attachments-framework | unchanged | explicitly include Django plus original requirement |
| Several extras | union | union | union with one compatible Django bound |

Extras only add requirements. A [core] extra cannot subtract Django. A
naive move of Django solely to [django] also loses the explicit supported
Django range on every old extra. Retain the five original requirements
verbatim and repeat the direct bound in each group. Treat a future change
to plain pip install django-storeroom as breaking even if an existing
environment happens to retain Django. Upgrades can leave an installed
Django masking the gap, fresh lock resolution or sync can omit it, and
future upgrades can stop enforcing its range. Existing Django users should
switch manifests to django-storeroom[django] during the bridge and regenerate
locks. Explicitly declare Django in the host when required there.

Keep root imports inert. Prefer keeping pure functions at the original path
and re-exporting from core. The inverse shim demonstrated here also preserves
object identity across paths but changes __module__ for new pickles. Do not
promise pickle downgrade safety. Avoid root star imports and global setup.
On explicit adapter access only, a future missing-Django message could name
the extra. Preserve errors from invalid settings and unrelated missing imports.
Announce any dependency change for at least one full supported bridge cycle,
document replacements in release and upgrade notes, and require a separately
approved breaking version. Avoid warnings during migration import.

## Runnable study and controls

From the checkout root, with assertions enabled, run serially.

~~~sh
export PATH=/runstate/home/tools/bin:$PATH RAYON_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
X=experiments/pure_core_lab
python -I -S "$X/core.py"
python "$X/inventory.py" > /runstate/home/core-inventory.txt
cmp "$X/inventory.txt" /runstate/home/core-inventory.txt
ruff check "$X"
ruff format --check "$X"
mypy --strict --cache-dir=/tmp/coretypes "$X"
unset STOREROOM_PG STOREROOM_S3
timeout -k 1 16 python -m django test --settings=tests.settings --parallel=1 tests.test_fields.Fields.test_contract tests.test_fields.Fields.test_admin_scope tests.test_fields.Fields.test_permission_denied_rollback tests.test_ui tests.test_downloads tests.test_hardening.Restore tests.test_hardening.Protection tests.test_upgrade_guards tests.test_documents.Documents.test_cancel
timeout -k 1 24 python -u "$X/run.py"
~~~

The first command alone needs only stdlib Python with sqlite3. The synthetic
Fuzzweave example publishes AA, minimizes to A, restores revision 1 as 3 and
prints b'AA' [3, 2, 1]. It neither loads Fuzzweave nor executes artifact bytes.
The parent harness uses packaging.Requirement. It edits only temporary copies
of TOML and source, checks package discovery patterns, Django bounds, original
extras and the naive missing direct bounds. It launches three isolated children.

1. Optional proposal with -I -S, no site paths. A meta-path guard denies
   non-stdlib external imports. Intentional models and SlateDB imports must
   trip it. The root, outbox, evidence and core succeed. Only the copied
   package is on the added path.
2. Unmodified Django package against the same independent expectations.
   The separate reference provides the fixture driver and exception names.
   The adapter calls real api.publish, api.restore, documents.read_bytes and
   Document.history. It never uses Archive for Django persistence.
3. Bridge copy adds core, relocates the actual outbox helper behind a shim
   and calls core.identifiers from reserve in place of its original loop.
   It leaves models, migrations and fields unchanged. Both Django children
   verify cold imports before Django, unconfigured settings, configured
   startup, 0010 with a document, migration to 0011, reopen, example migration,
   field paths, command discovery, system checks and no Storeroom drift.
   The bridge additionally runs a copied tests.upgrade_0011 in fresh processes.

All paths expect revisions 1,2,3, successful replay after head advancement,
conflict on changed bytes, expected head, restore source or operation, and
isolation across keys and tenants. Equal historical bytes at revisions 1
and 3 deliberately challenge source identity. Block denied replay and
source access. Same-length corruption ZZ must fail read and restore.

In the reference, Policy must return literal True. Source reads and writes
are separate decisions. The policy is a trusted host callback before SQL,
with no revocation-race guarantee. SQLite BEGIN IMMEDIATE covers the request
receipt, immutable source number, digest, size, bytes and revision in one
row. The head is derived from the maximum revision. An aborting trigger
rolls back the insert. Reopen and replay yield revision 4 exactly once.
No external object is left to recover. Single owner and tiny trusted fixtures
only. A hostile rewrite of both digest and content defeats this check.

In Django the caller must authorize source and read access. The host resolves
the source by tenant, key and number. reserve and write require autocommit.
Reservation checks full intent including metadata and restore upload identity.
Storage writes occur outside the final SQL transaction. Finalization checks
verified content and clearance, locks document and upload, checks permission
again, advances the head and publishes the revision and optional outbox
event atomically. A forced Revision.create error rolls the head back but
leaves a stored upload. Reuse its original request to finalize. Preserve
uncertain placement receipts and investigate before cleanup. The staged
upgrade drill also checks retained SQL bytes, holds, lost restore reply,
renames, empty reversal and refusal to reverse with occupied receipts.

These differences are intentional. The slice cannot replace provider identity,
multipart transfer, quotas, live authorization changes, retention, withdrawal,
hold evidence, clearance, cleanup, durable outbox, replica promotion, locking
across writers or crash recovery. It accepts small byte values, not the full
metadata or streaming contract. Passing it confers no compliance guarantee.

## Ranked risks and gates

1. **Critical — authorization or recovery regression.** Keep Django policy,
   transaction, idempotency and recovery paths authoritative. Stop on any
   changed replay, exposed bytes, lost receipt, hold or rollback discrepancy.
2. **Critical — historical import or schema break.** Require no drift, stable
   field deconstruction, old and new consumer migrations and command, signal,
   admin and template compatibility. No migration renumbering or reverse DDL.
3. **High — installation regression.** Require actual offline wheel and sdist
   builds, fresh and upgraded environments, old extras and combinations,
   lock regeneration and missing-extra diagnostics before a dependency flip.
   MANIFEST.in recursively includes experiments. Review sdist contents before
   any release even though setuptools package discovery selects storeroom*.
4. **High — import cycles and false portability.** Keep the core dependency
   direction one-way. Gate on no-site imports, settings-free use, adapter
   startup, async tests and the supported Python/Django/platform matrix.
5. **Medium — divergent behavior.** Use common conformance fixtures and
   differential tests on every extraction. Keep the reference private and
   avoid promising interchangeable persistence.

Start with stable leaf functions and shared input validation. Next introduce
the additive API and [django] bridge only after the above compatibility gates.
Keep the ORM and migrations in place. Reassess optional-by-default packaging
only after migration uptake and a separate release decision. If a gate fails,
retain the current dependency and imports. Roll back implementation by
restoring prior delegation within the same namespace and keeping shims for
adopted paths. Restore explicit Django constraints and last compatible locks
before host restart. Fence writes and reconcile effects if persistence ever
changes. This study needs no database conversion or rollback.

## Evidence and limits

CPython 3.13.18, Django 5.2.20, DRF 3.18.3, packaging 26.4, disposable SQLite
and local files. Twenty synchronous existing tests passed on the actual
checkout. Two runs of the isolated harness emitted matching results.
Ruff and strict mypy passed on study scripts. Dynamic imports and Django
objects use Any. The first mixed regression run was interrupted without a
usable result. Async remains unverified. A host default primary-key warning
was resolved by mirroring tests.settings. No pip, setuptools, wheel or build
module in the supplied environment. Wheel contents, installation behavior,
other platforms and versions, PostgreSQL, concurrency and real providers
remain unverified. No release or production edits.
