"""Tenant accounting and explicit placement. Storage aliases are operator controlled."""

from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from . import documents as d
from . import lifecycle
from .models import Replica, Upload


def usage(tenant):
    rows = Upload.objects.filter(document__tenant=tenant)
    groups = rows.values("state").annotate(count=Count("pk"), size=Sum("size"))
    states = {g["state"]: {"count": g["count"], "bytes": g["size"]} for g in groups}
    return {
        "states": states,
        "charged": sum(v["bytes"] for k, v in states.items() if k != "cancelled"),
        "replicas": Replica.objects.filter(upload__document__tenant=tenant).count(),
    }


def reuse(tenant, token, source_token, *, authorize):
    """Bind an existing authorized immutable object version to a fresh intent."""
    d._outside()
    token, source_token = (
        Upload._meta.pk.to_python(value) for value in (token, source_token)
    )
    with transaction.atomic():
        rows = (
            Upload.objects.select_related("document")
            .select_for_update()
            .filter(document__tenant=tenant, pk__in=[token, source_token])
            .order_by("pk")
        )
        pair = {r.pk: r for r in rows}
        if len(pair) != 2:
            raise Upload.DoesNotExist
        target = pair[token]
        source = pair[source_token]
        if not all(authorize(r.document, r) is True for r in (source, target)):
            raise PermissionError
        if (
            target.state != "reserved"
            or source.state != "published"
            or source.withdrawn
            or not source.version
            or source.version == "null"
            or (source.storage, source.size, source.digest)
            != (target.storage, target.size, target.digest)
        ):
            raise d.Conflict("Expected matching pinned content")
        d._verify(source)
        target.name = source.name
        target.version = source.version
        target.state = "stored"
        target.save(update_fields=["name", "version", "state"])


@dataclass(frozen=True)
class Placement:
    hot: str
    cold: str
    archive: str
    cold_after: timedelta = timedelta(days=30)
    archive_after: timedelta = timedelta(days=365)

    def __post_init__(self):
        lifecycle._validate(self.hot, self.cold, self.archive)
        if not timedelta() < self.cold_after < self.archive_after:
            raise ValueError("Expected increasing positive thresholds")

    def reserve(self, **kwargs):
        return d.reserve(storage=self.hot, **kwargs)

    def transition(self, tenant, token, *, apply=False):
        row = Upload.objects.select_related("revision").get(
            document__tenant=tenant, pk=token, state="published", withdrawn=None
        )
        age = timezone.now() - row.revision.published
        alias = (
            self.archive
            if age >= self.archive_after
            else self.cold
            if age >= self.cold_after
            else self.hot
        )
        return migrate(tenant, token, alias, apply=apply)


def migrate(tenant, token, alias, *, apply=False):
    """Copy then recheck primary identity before verified promotion."""
    d._outside()
    lifecycle._validate(alias)
    row = Upload.objects.get(
        pk=token, document__tenant=tenant, state="published", withdrawn=None
    )
    plan = {"from": row.storage, "to": alias, "bytes": row.size, "changed": False}
    if alias == row.storage:
        return plan
    if row.locked_until and row.locked_until > timezone.now():
        raise d.Conflict("Protected primary")
    if not apply:
        return plan
    replica = lifecycle.replicate(tenant, token, alias)
    with transaction.atomic():
        current = lifecycle._row(tenant, token)
        if lifecycle._location(current) != lifecycle._location(row):
            raise d.Conflict("Primary changed")
        lifecycle.promote(tenant, token, replica.pk, apply=True)
    return {**plan, "changed": True}
