"""One durable checkpoint per revision and operator batch."""

from django.db import transaction
from django.utils import timezone

from . import documents as d
from . import lifecycle as life
from .models import Move, Replica


def prepare(tenant, token, batch, destination):
    life._validate(batch, destination)
    with transaction.atomic():
        row = life._row(tenant, token)
        step, created = Move.objects.get_or_create(
            batch=batch,
            upload=row,
            defaults=dict(source=life._location(row), destination=destination),
        )
        if step.destination != destination or step.source["storage"] == destination:
            raise d.Conflict("Invalid destination")
        return step


def advance(tenant, step_id, *, rollback=False, inspect=False):
    """Inspect, resume copy and cutover, or return to exact original version."""
    d._outside()
    steps = Move.objects.filter(upload__document__tenant=tenant)
    step = steps.get(pk=step_id)
    if not (rollback or inspect or step.copied_id or step.state == "reverted"):
        row = step.upload
        if row.locked_until and row.locked_until > timezone.now():
            raise d.Conflict("Protected primary")
        if life._location(row) != step.source:
            raise d.Conflict("Primary changed")
        replica = life.replicate(tenant, row.pk, step.destination)
        steps.filter(pk=step_id, state="planned", copied=None).update(
            copied=replica, state="copied"
        )
    with transaction.atomic():
        row = life._row(tenant, step.upload_id)
        step = Move.objects.select_for_update().get(pk=step_id, upload=row)
        expected = life._location(step.copied) if step.state == "moved" else step.source
        if life._location(row) != expected:
            raise d.Conflict("Primary changed")
        if inspect:
            d._verify(row)
            if step.copied_id:
                life.promote(tenant, row.pk, step.copied_id)
            return step.state
        if rollback:
            if step.state == "moved":
                original = Replica.objects.filter(upload=row, **step.source).first()
                life.promote(tenant, row.pk, original.pk, apply=True)
            step.state = "reverted"
        elif step.state == "copied":
            life.promote(tenant, row.pk, step.copied_id, apply=True)
            step.state = "moved"
        elif step.state != "moved":
            raise d.Conflict(step.state)
        step.save(update_fields=["state"])
        return step.state
