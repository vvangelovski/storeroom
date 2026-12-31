"""Offline recovery of missing active holds from a trusted tenant snapshot."""

import re
from datetime import datetime
from hashlib import sha256

from django.conf import settings
from django.db import transaction

from .documents import Conflict
from .evidence import HoldRecord, RevisionRecord, Snapshot, encode, plan
from .models import Hold, RecoveryClearance, Upload


def _pin(tenant: str) -> dict[str, str]:
    incident = getattr(settings, "STOREROOM_RECOVERY_INCIDENT", None)
    pins = getattr(settings, "STOREROOM_HOLD_DIGESTS", {})
    digest = pins.get(tenant) if isinstance(pins, dict) else None
    if (
        not isinstance(incident, str)
        or not incident.strip()
        or len(incident) > 128
        or not isinstance(digest, str)
        or not re.fullmatch("[0-9a-f]{64}", digest)
    ):
        raise Conflict("Missing recovery incident or trusted tenant digest")
    return dict(tenant=tenant, incident=incident, digest=digest)


def require_clearance(tenant: str) -> None:
    if hasattr(settings, "STOREROOM_RECOVERY_INCIDENT") or hasattr(
        settings, "STOREROOM_HOLD_DIGESTS"
    ):
        if not RecoveryClearance.objects.filter(**_pin(tenant)).exists():
            raise Conflict("Reconcile hold evidence before reopening this tenant")


def _stamp(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _snapshot(tenant: str, *, lock: bool = False) -> Snapshot:
    if not isinstance(tenant, str) or not tenant.strip() or len(tenant) > 128:
        raise ValueError("Invalid tenant")
    rows = Upload.objects.filter(document__tenant=tenant, state="published").order_by(
        "pk"
    )
    if lock:
        rows = rows.select_for_update()
    revisions: dict[str, RevisionRecord] = {}
    for row in rows:
        revision = row.revision
        if revision.document_id != row.document_id:
            raise Conflict("Inconsistent revision")
        revisions[str(row.pk)] = RevisionRecord(
            storage=row.storage,
            name=row.name,
            version=row.version,
            key=row.document.key,
            number=revision.number,
            digest=row.digest,
            withdrawn=_stamp(row.withdrawn),
            withdrawn_by=row.withdrawn_by,
            retain_until=_stamp(row.retain_until),
            locked_until=_stamp(row.locked_until),
            holds={
                h.reference: HoldRecord(
                    actor=h.actor,
                    created=h.created.isoformat(),
                    released=_stamp(h.released),
                    released_by=h.released_by,
                )
                for h in row.hold_set.all()
            },
        )
    return Snapshot(schema=1, tenant=tenant, revisions=revisions)


def export_holds(tenant: str) -> bytes:
    """Export while quiesced. Preserve bytes and pin independently of backups."""
    return encode(_snapshot(tenant))


def reconcile_holds(tenant: str, evidence: bytes, *, apply: bool = False) -> int:
    """Require exact agreement except for missing, still active holds."""
    pin = _pin(tenant)
    if type(evidence) is not bytes or sha256(evidence).hexdigest() != pin["digest"]:
        raise Conflict("Untrusted hold evidence")
    with transaction.atomic():
        current = _snapshot(tenant, lock=True)
        try:
            missing = plan(current, evidence)
        except ValueError as exc:
            raise Conflict(str(exc)) from exc
        if apply:
            for token, ref, actor, created in missing:
                hold = Hold.objects.create(upload_id=token, reference=ref, actor=actor)
                Hold.objects.filter(pk=hold.pk).update(created=created)
            if export_holds(tenant) != evidence:
                raise Conflict("Hold reconciliation failed verification")
            RecoveryClearance.objects.update_or_create(
                tenant=tenant,
                defaults=dict(incident=pin["incident"], digest=pin["digest"]),
            )
        return len(missing)
