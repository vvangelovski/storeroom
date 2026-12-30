import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.module_loading import import_string

from storeroom import workers


class Command(BaseCommand):
    help = (
        "Show tenant metrics, dispatch publication events or audit and repair one page."
    )

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("metrics", "dispatch", "reconcile"))
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument("--after")
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, tenant, limit, after, apply, **kwargs):
        if (
            not tenant.strip()
            or not 1 <= limit <= 1000
            or (action != "reconcile" and after)
            or (action == "metrics" and apply)
        ):
            raise CommandError("Check tenant, limit and action flags")
        if action == "dispatch" and not apply:
            raise CommandError("Use metrics for preview, or dispatch --apply")
        try:
            if action == "metrics":
                result = workers.metrics(tenant)
            elif action == "dispatch":
                handler = settings.STOREROOM_EVENT_HANDLER
                if isinstance(handler, str):
                    handler = import_string(handler)
                if not callable(handler):
                    raise CommandError("Configure a callable handler")
                result = workers.dispatch(tenant, handler, limit=limit)
            else:
                for item in workers.reconcile(
                    tenant, after=after, apply=apply, limit=limit
                ):
                    self.stdout.write(json.dumps(item))
                return
        except Exception as exc:
            raise CommandError(f"Worker stopped ({type(exc).__name__})") from None
        self.stdout.write(json.dumps(result))
        if result.get("failed") or result.get("lost"):
            raise CommandError("Delivery incomplete")
