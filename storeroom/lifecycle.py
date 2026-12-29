"""Application retention and verified copy operations. Source bytes are preserved."""

from copy import copy
from uuid import uuid4
from django.core.files import File
from django.core.files.storage import storages
from django.db import transaction
from django.utils import timezone
from .documents import Conflict, _verify, _outside, open_revision
from .models import Upload, Hold, Replica
from .versions import latest


def _row(tenant, token):
    return Upload.objects.select_for_update().get(
        pk=token, document__tenant=tenant, state="published", withdrawn=None
    )


def _validate(*args):
    if any(not isinstance(v, str) or not v.strip() or len(v) > 128 for v in args):
        raise ValueError("Invalid identifier")


@transaction.atomic
def retain(tenant, token, until):
    if timezone.is_naive(until) or until <= timezone.now():
        raise ValueError("Use a future aware time")
    row = _row(tenant, token)
    if row.retain_until and row.retain_until > until:
        raise Conflict("Cannot shorten retention")
    row.retain_until = until
    row.save(update_fields=["retain_until"])


@transaction.atomic
def hold(tenant, token, reference, actor):
    _validate(reference, actor)
    row = _row(tenant, token)
    item, _ = Hold.objects.get_or_create(
        upload=row, reference=reference, defaults={"actor": actor}
    )
    if item.released:
        raise Conflict("Use a new hold reference")
    return item


@transaction.atomic
def release(tenant, token, reference, actor):
    _validate(reference, actor)
    row = _row(tenant, token)
    return Hold.objects.filter(upload=row, reference=reference, released=None).update(
        released=timezone.now(), released_by=actor
    )


@transaction.atomic
def withdraw(tenant, token, actor, *, apply=False):
    _validate(actor)
    row = _row(tenant, token)
    now = timezone.now()
    if (row.retain_until and row.retain_until > now) or row.hold_set.filter(
        released=None
    ).exists():
        raise Conflict("Protected revision")
    if apply:
        row.withdrawn = now
        row.withdrawn_by = actor
        row.save(update_fields=["withdrawn", "withdrawn_by"])
    return row


def replicate(tenant, token, alias):
    _outside()
    _validate(alias)
    row = Upload.objects.select_related("document").get(
        pk=token, document__tenant=tenant, state="published", withdrawn=None
    )
    target = storages[alias]
    with open_revision(tenant, row.document.key, row.revision.number) as snapshot:
        name = target.save(f"storeroom/{uuid4().hex}", File(snapshot))
    candidate = copy(row)
    candidate.name = name
    candidate.storage = alias
    candidate.version = latest(alias, name)
    _verify(candidate)
    return Replica.objects.create(
        upload=row, storage=alias, name=name, version=candidate.version
    )


def _location(obj):
    return dict(storage=obj.storage, name=obj.name, version=obj.version)


@transaction.atomic
def promote(tenant, token, replica_id, *, apply=False):
    row = _row(tenant, token)
    replica = Replica.objects.get(upload=row, pk=replica_id)
    candidate = copy(row)
    for k, v in _location(replica).items():
        setattr(candidate, k, v)
    _verify(candidate)
    if apply and _location(row) != _location(replica):
        Replica.objects.create(upload=row, **_location(row))
        Upload.objects.filter(pk=row.pk).update(**_location(replica))
    return replica
