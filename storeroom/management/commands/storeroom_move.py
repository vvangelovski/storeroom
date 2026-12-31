"""Plan a frozen list, then operate only on that tenant's checkpoints."""

import json

from django.core.files.storage import storages
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from storeroom import moves
from storeroom.models import Move, Upload


class Command(BaseCommand):
    def add_arguments(self, p):
        p.add_argument("action", choices=("plan", "advance", "inspect", "rollback"))
        p.add_argument("--tenant", required=True)
        p.add_argument("--batch", required=True)
        p.add_argument("--source")
        p.add_argument("--destination")
        p.add_argument("--apply", action="store_true")

    def handle(self, action, tenant, batch, source, destination, apply, **options):
        steps = Move.objects.filter(upload__document__tenant=tenant, batch=batch)
        if not tenant.strip() or not batch.strip() or len(batch) > 128:
            raise CommandError("Invalid scope")
        if action == "plan":
            if not source or not destination or source == destination or steps.exists():
                raise CommandError("Choose distinct aliases and a fresh batch")
            storages[source]
            storages[destination]
            rows = Upload.objects.filter(
                document__tenant=tenant,
                state="published",
                withdrawn=None,
                storage=source,
            ).order_by("pk")
            with transaction.atomic():
                for row in rows.iterator(chunk_size=100):
                    if apply:
                        step = moves.prepare(tenant, row.pk, batch, destination)
                        if step.source["storage"] != source:
                            raise CommandError("Source changed")
                    self.stdout.write(
                        json.dumps(dict(token=str(row.pk), size=row.size))
                    )
            return
        if (
            source
            or destination
            or not steps.exists()
            or apply == (action == "inspect")
        ):
            raise CommandError(
                "Inspect a known batch or explicitly apply advance/rollback"
            )
        for pk in (
            steps.order_by("pk").values_list("pk", flat=True).iterator(chunk_size=100)
        ):
            state = moves.advance(
                tenant, pk, rollback=action == "rollback", inspect=action == "inspect"
            )
            self.stdout.write(json.dumps(dict(step=pk, state=state)))
