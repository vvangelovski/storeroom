"""Bounded worker entry points. No broker required."""

from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.utils import timezone

from . import documents as d
from . import maintenance
from .core import publication_key as publication_key
from .models import Event, Upload
from .policies import usage
from .protection import require_clearance


def dispatch(tenant, handler, *, limit=50):
    """Lease, invoke outside the transaction, then acknowledge only our lease."""
    d._outside()
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Expected limit from 1 to 1000")
    require_clearance(tenant)
    counts = {"delivered": 0, "failed": 0, "lost": 0}
    for _ in range(limit):
        with transaction.atomic():
            now = timezone.now()
            event = (
                Event.objects.select_for_update()
                .filter(
                    revision__document__tenant=tenant,
                    delivered=None,
                    available__lte=now,
                )
                .order_by("available", "pk")
                .first()
            )
            if event is None:
                break
            event.lease = uuid4()
            event.attempts += 1
            event.available = now + timedelta(minutes=5)
            event.save(update_fields=["lease", "attempts", "available"])
            rev = event.revision
            payload = {
                "id": event.pk,
                "type": "revision.published",
                "tenant": tenant,
                "key": rev.document.key,
                "number": rev.number,
                "token": str(rev.upload_id),
            }
        try:
            handler(payload)
        except Exception:
            updates = {
                "available": timezone.now()
                + timedelta(seconds=min(3600, 2 ** min(12, event.attempts)))
            }
            outcome = "failed"
        else:
            updates = {"delivered": timezone.now()}
            outcome = "delivered"
        owned = Event.objects.filter(
            pk=event.pk, lease=event.lease, delivered=None
        ).update(lease=None, **updates)
        counts[outcome if owned else "lost"] += 1
    return counts


def reconcile(tenant, *, apply=False, after=None, limit=50):
    """One bounded page. Repair only a damaged primary with a verified replica."""
    d._outside()
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError("Invalid page size")
    rows = Upload.objects.filter(
        document__tenant=tenant, state="published", withdrawn=None
    )
    if after is not None:
        rows = rows.filter(pk__gt=after)
    for token in list(rows.order_by("pk").values_list("pk", flat=True)[:limit]):
        report = maintenance.audit(tenant, token)
        candidate = next(
            (r["id"] for r in report["replicas"] if r["status"] == "verified"), None
        )
        action = "healthy"
        if report["primary"] != "verified":
            action = "unrecoverable" if candidate is None else "candidate"
            if apply and candidate:
                maintenance.repair(tenant, token, candidate, apply=True)
                action = "repaired"
        elif any(r["status"] != "verified" for r in report["replicas"]):
            action = "degraded"
        yield {"token": str(token), "action": action, **report}


def metrics(tenant):
    pending = Event.objects.filter(revision__document__tenant=tenant, delivered=None)
    return {
        **usage(tenant),
        "pending": pending.count(),
        "retrying": pending.filter(attempts__gt=0).count(),
        "due": pending.filter(available__lte=timezone.now()).count(),
    }
