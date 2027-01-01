"""Copy a frozen tenant inventory and emit a private JSON-lines ledger."""

import json
from hashlib import sha256

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, ObjectDoesNotExist
from django.core.management.base import BaseCommand, CommandError
from django.db.models import FileField

from storeroom import api, core
from storeroom import documents as d
from storeroom.models import Document

REQUEST = "legacy-v1"


def fingerprint(stream):
    digest = sha256()
    size = 0
    while block := stream.read(65536):
        digest.update(block)
        size += len(block)
    return size, digest.hexdigest()


def inspect_file(file, tenant, key, apply, verify):
    name = file.name
    filename = name.rsplit("/", 1)[-1]
    with file.storage.open(name, "rb") as source:
        size, digest = fingerprint(source)
    if size != file.size:
        raise ValueError("Source size changed")
    core.validate_upload(
        tenant=tenant,
        key=key,
        request=REQUEST,
        expected=0,
        size=size,
        digest=digest,
        filename=filename,
    )
    info = dict(
        tenant=tenant,
        key=key,
        name=name,
        size=size,
        digest=digest,
        request=REQUEST,
        status="preview",
    )
    if not (apply or verify):
        return info

    def matches(doc, row):
        return (
            doc.tenant == tenant
            and doc.key == key
            and row.document_id == doc.pk
            and row.request == REQUEST
            and row.expected == 0
            and row.filename == filename
            and row.size == size
            and row.digest == digest
        )

    if apply:
        api.import_file(
            file,
            tenant=tenant,
            key=key,
            request=REQUEST,
            expected=0,
            authorize=matches,
            apply=True,
        )
    doc = Document.objects.get(tenant=tenant, key=key)
    rev = doc.revision_set.select_related("upload").get(number=1)
    if doc.head != 1 or doc.revision_set.count() != 1 or not matches(doc, rev.upload):
        raise d.Conflict("Unexpected history or source mismatch")
    with doc.open(1) as stored:
        if fingerprint(stored) != (size, digest):
            raise d.Unverified("Copy mismatch")
    return dict(info, number=1, status="verified")


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("model")
        p.add_argument("field")
        p.add_argument("--tenant", required=True)
        mode = p.add_mutually_exclusive_group()
        mode.add_argument("--apply", action="store_true")
        mode.add_argument("--verify", action="store_true")

    def handle(self, model, field, tenant, apply, verify, **options):
        try:
            cls = apps.get_model(model)
            source = cls._meta.get_field(field)
            cls._meta.get_field("tenant")
        except (FieldDoesNotExist, LookupError, ValueError) as error:
            raise CommandError(
                "Expected installed model with tenant and file fields"
            ) from error
        if not isinstance(source, FileField) or not tenant.strip():
            raise CommandError("Expected FileField and nonempty tenant")
        rows = cls._default_manager.filter(tenant=tenant)
        if (
            cls._base_manager.filter(tenant=tenant)
            .exclude(pk__in=rows.values("pk"))
            .exists()
        ):
            raise CommandError("Default manager hides tenant rows")
        for obj in rows.order_by("pk").iterator():
            if obj.tenant != tenant:
                raise CommandError("Tenant mismatch")
            file = getattr(obj, field)
            if not file:
                continue
            key = f"{cls._meta.label_lower}:{field}:{obj.pk}"
            try:
                info = inspect_file(file, tenant, key, apply, verify)
            except (
                OSError,
                ObjectDoesNotExist,
                ValueError,
                d.Conflict,
                d.Unverified,
            ) as error:
                raise CommandError(
                    f"{key}: {type(error).__name__} (check source, access and history)"
                ) from error
            self.stdout.write(json.dumps(info, sort_keys=True))
            self.stdout.flush()
