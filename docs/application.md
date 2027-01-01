# Attach a versioned document to a Django model

Run `python -m examples.contracts` from the checkout after installing the
package. It creates a temporary database and two private media directories.
The [example](https://github.com/vvangelovski/storeroom/blob/main/examples/contracts/__main__.py) signs an agreement, corrects
it, attaches evidence, restores a missing primary and delivers three events.
The final JSON should include two revisions, one attachment, three deliveries
and a true restored flag. The demo deletes one synthetic file in its temporary
directory. It does not read production settings.

## Model and form

Add `storeroom` to INSTALLED_APPS. Use a stable tenant identifier and treat it
as immutable. Make and apply migrations in the host app.

```python
from django.db import models
from storeroom.fields import DocumentCollectionField, DocumentField


class Contract(models.Model):
    tenant = models.CharField(max_length=128)
    agreement = DocumentField()
    evidence = DocumentCollectionField(blank=True)
```

The foreign key uses PROTECT and points to the logical document. A collection
is an unordered many-to-many relation. Neither relation pins a particular
revision. For a signed instrument, also store the agreed revision number or
a protected reference to Revision. A later correction changes the head.

By default the fields offer no choices. Exclude the tenant from editable
fields, bind it on the server, and supply a permission-filtered queryset
before rendering **and** before validation.

```python
from django.forms import modelform_factory
from storeroom.fields import scope_form

ContractForm = modelform_factory(Contract, fields=["agreement", "evidence"])
form = ContractForm(
    request.POST if request.method == "POST" else None,
    instance=Contract(tenant=request.tenant),
)
scope_form(form, request.tenant, allowed=visible_documents(request.user))
```

For Django admin put DocumentAdminMixin before admin.ModelAdmin. Override
storeroom_documents(request) to return the tenant **and** permission-filtered
queryset. Scope the admin's get_queryset and assign the tenant yourself.
DocumentSelect shows the key and head. No admin registration is automatic.

Normal saves check the agreement's tenant. Collection add/set checks new
links against the owner's tenant. Direct SQL, bulk updates, through-table
writes and changes to tenant columns can bypass model checks. Do not expose
these operations to users. These guards do not implement authorization.
Use one default database for Storeroom and its relations.

## Publish and retrieve

The caller must authenticate, authorize the tenant and document, and limit the
source size before calling the API. In an ATOMIC_REQUESTS app use a separate
non-atomic endpoint for uploads. Save the resulting reference in a short
business transaction. A rollback of that transaction leaves a published
revision to reconcile.

```python
from storeroom import api, documents

revision = api.publish(
    tenant,
    "agreement-42",
    uploaded_file,
    request=operation_id,
    expected=0,
    authorize=can_publish,
    filename="agreement.pdf",
    content_type="application/pdf",
)
contract = Contract.objects.create(tenant=tenant, agreement=revision.document)
with contract.agreement.open(revision.number) as snapshot:
    consume(snapshot)
```

The source is read from its current position into temporary disk and remains
caller-owned. Use the same request ID, metadata, starting head and bytes on
retry. can_publish(document, upload) must explicitly return True. It runs
inside reservation and publication transactions and may receive an unsaved
upload. Keep checks side-effect free. The application decides whether to
retry a stale head. A failed storage write may need [recovery](recovery.md).

- Call contract.agreement.publish(source, request=..., expected=...,
  authorize=...) for later revisions. history() returns active revisions,
  newest first. A model save never publishes content.
- For small objects, documents.read_bytes(tenant, key, number, limit=8388608)
  rejects larger reservations before reading. The limit bounds content size,
  not total process memory. Use open_revision for large snapshots.
- Await api.apublish with the same arguments in async code. Iterate
  api.chunks(tenant, key, number) with async for. The implementation uses
  Django's thread-sensitive adapter. It verifies the entire snapshot before
  yielding any bytes. Close early with contextlib.aclosing.
- Use lifecycle.hold, retain and replicate explicitly. Model declarations
  do not silently change retention, schedule copies or weaken verification.

## Replace an existing FileField

Add a nullable DocumentField alongside the original. For each authorized
record call api.import_file(instance.legacy, tenant=tenant, key=key,
request=stable_id, expected=0, authorize=can_publish). The default preview
returns name, size and target key. Repeat with apply=True, store the resulting
revision.document, and compare the historical bytes before switching reads.
An interrupted batch can replay the same IDs. Keep originals until your
rollback period ends. No source file is moved or deleted. Skip empty fields
and resolve stale heads explicitly. Grant read access to the old file in
the caller before either preview or import.
