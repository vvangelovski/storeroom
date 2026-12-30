"""Import a tenant's legacy FileField without modifying its rows."""

import json
from hashlib import sha256

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db.models import FileField

from storeroom import api
from storeroom import documents as d


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("model")
        p.add_argument("field")
        p.add_argument("--tenant", required=True)
        p.add_argument("--apply", action="store_true")

    def handle(self, model, field, tenant, apply, **options):
        cls = apps.get_model(model)
        if not isinstance(cls._meta.get_field(field), FileField):
            raise CommandError("Expected FileField")
        for obj in cls.objects.filter(tenant=tenant).order_by("pk").iterator():
            file = getattr(obj, field)
            if not file:
                continue
            key = f"{cls._meta.label_lower}:{field}:{obj.pk}"
            if len(key) > 128:
                raise CommandError("Key too long")
            args = dict(
                tenant=tenant,
                key=key,
                request="legacy-v1",
                expected=0,
                authorize=lambda doc, row, k=key: doc.tenant == tenant and doc.key == k,
            )
            info = api.import_file(file, **args)
            if apply:
                try:
                    rev = api.import_file(file, **args, apply=True)
                    with rev.document.open(rev.number) as verified:
                        info.update(number=rev.number, digest=sha256_stream(verified))
                except (ValueError, d.Conflict, d.Unverified) as error:
                    raise CommandError(f"{key}: {error}") from error
            self.stdout.write(json.dumps(info))


def sha256_stream(stream):
    h = sha256()
    while data := stream.read(65536):
        h.update(data)
    return h.hexdigest()
