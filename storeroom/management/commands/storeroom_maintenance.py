import json
from datetime import timedelta
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from storeroom import maintenance as ops
from storeroom.documents import Conflict, Unverified
from storeroom.models import Replica, Upload


class Command(BaseCommand):
    help = "Audit copies, repair a primary, expire idle staging or collect SQL parts."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("audit", "repair", "collect", "expire"))
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--token", type=UUID)
        parser.add_argument("--replica", type=int)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--hours", type=int, default=None)

    def handle(self, action, tenant, token, replica, apply, hours, **options):
        if hours is None:
            hours = 168 if action == "expire" else 24
        if (
            (action == "expire" and hours == 0)
            or not tenant.strip()
            or not 0 <= hours <= 876000
            or (apply and (not token or action == "audit"))
        ):
            raise CommandError(
                "Check tenant and hours. Apply requires one repair, expiry or collection token."
            )
        if (action == "repair" and not (token and replica)) or (
            action != "repair" and replica is not None
        ):
            raise CommandError("Repair requires both --token and --replica")
        rows = Upload.objects.filter(document__tenant=tenant)
        if action == "expire":
            rows = rows.filter(state="staging")
        elif action == "collect":
            rows = rows.filter(
                state__in=("published", "cancelled"), part__isnull=False
            ).distinct()
        else:
            rows = rows.filter(state="published", withdrawn=None)
        if token:
            rows = rows.filter(pk=token)
        bad = found = False
        for pk in (
            rows.order_by("pk").values_list("pk", flat=True).iterator(chunk_size=100)
        ):
            found = True
            try:
                if action == "audit":
                    data = ops.audit(tenant, pk)
                    bad |= data["primary"] != "verified" or any(
                        r["status"] != "verified" for r in data["replicas"]
                    )
                elif action == "expire":
                    data = {
                        "eligible": ops.expire(
                            tenant, pk, idle=timedelta(hours=hours), apply=apply
                        )
                    }
                elif action == "repair":
                    data = {"replica": ops.repair(tenant, pk, replica, apply=apply).pk}
                else:
                    data = {
                        "parts": ops.collect(
                            tenant, pk, age=timedelta(hours=hours), apply=apply
                        )
                    }
            except (
                Conflict,
                Unverified,
                Upload.DoesNotExist,
                Replica.DoesNotExist,
                FileNotFoundError,
            ) as exc:
                raise CommandError(type(exc).__name__) from None
            except Exception:
                raise CommandError(
                    "Check failed. Inspect provider and database health."
                ) from None
            self.stdout.write(json.dumps({"token": str(pk), "apply": apply, **data}))
        if bad or (token and not found):
            raise CommandError("Unhealthy copies or no matching upload")
