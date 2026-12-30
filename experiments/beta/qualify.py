"""Run from a configured Django shell on a disposable, isolated sandbox only."""

from hashlib import sha256
from uuid import uuid4

from django.core.files.storage import storages

from storeroom import documents as d
from storeroom import moves, multipart, versions
from storeroom.models import Move, Upload


def qualify(alias, backup, *, expected, write=False):
    """Check declared features before any trial. Never change provider settings."""
    if alias == backup:
        raise ValueError("Use separate aliases")
    storages[backup]
    offered = versions.validate(alias)
    if offered != frozenset(expected):
        raise versions.Unsupported("Unexpected capabilities")
    result = {"alias": alias, "backup": backup, "features": sorted(offered)}
    if not write:
        return result
    tenant = "trial-" + uuid4().hex
    data = b"qualification"
    digest = sha256(data).hexdigest()

    def allow(doc, row):
        return doc.tenant == tenant and doc.key == "probe"

    row = d.reserve(
        tenant=tenant,
        key="probe",
        request="resume",
        expected=0,
        size=len(data),
        digest=digest,
        storage=alias,
        authorize=allow,
    )
    key = (tenant, row.pk)
    multipart.put(*key, 0, data, digest=digest, authorize=allow)
    if multipart.status(*key, authorize=allow)["received"] != [(0, digest)]:
        raise RuntimeError("Resume manifest mismatch")
    if multipart.put(*key, 0, data, digest=digest, authorize=allow):
        raise RuntimeError("Unexpected replay")
    multipart.assemble(*key, authorize=allow)
    d.finalize(*key, authorize=allow)
    row.refresh_from_db()
    if bool(row.version) != ("latest" in offered):
        raise RuntimeError("Pin mismatch")
    try:
        d.read_bytes(tenant + "-other", "probe", 1)
    except d.Revision.DoesNotExist:
        pass
    else:
        raise RuntimeError("Tenant isolation failed")
    step = moves.prepare(*key, "trial", backup)
    for rollback in [False, True]:
        moves.advance(tenant, step.pk, rollback=rollback)
        moves.advance(tenant, step.pk, inspect=True)
        if d.read_bytes(tenant, "probe", 1) != data:
            raise RuntimeError("Copy mismatch")
    if Upload.objects.get(pk=row.pk).version != row.version:
        raise RuntimeError("Lost version")
    result.update(
        tenant=tenant,
        upload=str(row.pk),
        primary=Move.objects.get(pk=step.pk).source,
        replicas=list(row.replica_set.values("storage", "name", "version")),
    )
    return result
