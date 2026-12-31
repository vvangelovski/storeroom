"""Trusted operators only. Unknown objects are never deletion candidates."""

import re
from copy import copy
from datetime import timedelta

from django.core.files.storage import storages
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from . import documents as d
from .lifecycle import _location, _row, promote
from .models import PendingCopy, Replica, Upload


def collect(tenant, token, *, age=timedelta(days=1), apply=False):
    """Collect SQL buffers only after publication or cancellation."""
    from .protection import require_clearance

    require_clearance(tenant)
    if age < timedelta(0):
        raise ValueError("Negative age")
    with transaction.atomic():
        row = Upload.objects.select_for_update().get(document__tenant=tenant, pk=token)
        if row.state not in ("published", "cancelled"):
            raise d.Conflict("Upload still active")
        if row.pending_name:
            raise d.Conflict("Recover storage locator before collection")
        parts = row.part_set.all()
        newest = parts.aggregate(last=Max("created"))["last"]
        if not newest or newest > timezone.now() - age:
            return 0
        if row.state == "published":
            # Keep the placement lock through verification and deletion. Never
            # trust an earlier preview or assume that a replica still exists.
            d._verify(row)
            if not Upload.objects.filter(
                pk=row.pk,
                state="published",
                digest=row.digest,
                size=row.size,
                **_location(row),
            ).exists():
                raise d.Conflict("Primary changed during collection")
        count = parts.count()
        if apply:
            from .stage import backend

            for alias, key in (
                parts.exclude(stage="").values_list("stage", "locator").iterator()
            ):
                transaction.on_commit(
                    lambda alias=alias, key=key: backend(alias).discard(key),
                    robust=True,
                )
            parts.delete()
        return count


def pending_copies(tenant, token):
    """Private inventory only. Reconcile with provider records before acting."""
    row = d._lookup(tenant, token)
    return row.pendingcopy_set.order_by("pk").values_list("storage", "name")


def untracked(alias):
    """Global alias inventory, including all tenants. Report current keys only."""
    try:
        _, files = storages[alias].listdir("storeroom")
    except FileNotFoundError:
        return
    names = [
        f"storeroom/{name}" for name in files if re.fullmatch("[0-9a-f]{32}", name)
    ]
    for start in range(0, len(names), 400):
        batch = set(names[start : start + 400])
        batch.difference_update(
            Upload.objects.filter(storage=alias, pending_name__in=batch).values_list(
                "pending_name", flat=True
            )
        )
        for model in (Upload, Replica, PendingCopy):
            batch.difference_update(
                model.objects.filter(storage=alias, name__in=batch).values_list(
                    "name", flat=True
                )
            )
        yield from sorted(batch)


def _check(row):
    try:
        d._verify(row)
    except (FileNotFoundError, d.MissingObject):
        return "missing"
    except d.VersionMismatch:
        raise
    except d.Unverified:
        return "mismatch"
    return "verified"


def audit(tenant, token):
    """Verify distinct copies. Unexpected provider errors abort the report."""
    row = Upload.objects.get(
        document__tenant=tenant, pk=token, state="published", withdrawn=None
    )
    result = {"primary": _check(row), "replicas": []}
    seen = {tuple(_location(row).values())}
    for replica in row.replica_set.order_by("pk"):
        location = _location(replica)
        identity = tuple(location.values())
        if identity in seen:
            continue
        seen.add(identity)
        candidate = copy(row)
        for key, value in location.items():
            setattr(candidate, key, value)
        result["replicas"].append({"id": replica.pk, "status": _check(candidate)})
    return result


def repair(tenant, token, replica_id, *, apply=False):
    """Fail closed on healthy primary, transport errors and protected versions."""
    d._outside()
    with transaction.atomic():
        row = _row(tenant, token)
        if _check(row) == "verified":
            raise d.Conflict("Primary healthy")
        if row.locked_until and row.locked_until > timezone.now():
            raise d.Conflict("Protected primary")
        return promote(tenant, token, replica_id, apply=apply)


def expire(tenant, token, *, idle=timedelta(days=7), apply=False):
    """Cancel only idle staging rows. A late part or assembly wins if committed first."""
    if idle <= timedelta(0):
        raise ValueError("Use a positive idle interval")
    with transaction.atomic():
        row = Upload.objects.select_for_update().get(document__tenant=tenant, pk=token)
        if row.state != "staging":
            raise d.Conflict("Expected staging")
        last = row.part_set.aggregate(last=Max("created"))["last"]
        if last is None or last > timezone.now() - idle:
            return False
        if apply:
            row.state = "cancelled"
            row.save(update_fields=["state"])
        return True


@transaction.atomic
def recover_locator(tenant, token, *, apply=False):
    """Attach only the recorded save receipt. Never revive or delete an object."""
    row = Upload.objects.select_for_update().get(document__tenant=tenant, pk=token)
    if not row.pending_name:
        return False
    if row.state not in ("writing", "cancelled"):
        raise d.Conflict("Unexpected pending locator")
    if apply:
        row.name, row.pending_name = row.pending_name, ""
        row.save(update_fields=["name", "pending_name"])
    return True
