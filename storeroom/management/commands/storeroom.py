import json
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.module_loading import import_string

from storeroom.documents import Conflict, Unverified, finalize
from storeroom.models import Upload
from storeroom.recovery import inspect_upload


class Command(BaseCommand):
    help = "Inspect, verify or reconcile one tenant's uploads. Only reconcile --token UUID --apply can publish."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["inspect", "verify", "reconcile"])
        parser.add_argument("--tenant", required=True)
        parser.add_argument("--token", type=UUID)
        parser.add_argument(
            "--older-than",
            type=int,
            default=0,
            help="Minimum reservation age in seconds",
        )
        parser.add_argument("--apply", action="store_true")

    def handle(self, action, tenant, token, older_than, apply, **options):
        if not tenant.strip() or older_than < 0:
            raise CommandError("Expected a tenant and nonnegative age")
        if apply and (action != "reconcile" or not token):
            raise CommandError("Apply requires reconcile and a single --token")
        rows = (
            Upload.objects.select_related("document")
            .filter(document__tenant=tenant)
            .order_by("created", "pk")
        )
        if older_than:
            rows = rows.filter(
                created__lte=timezone.now() - timedelta(seconds=older_than)
            )
        if token:
            rows = rows.filter(pk=token)
        elif action == "reconcile":
            rows = rows.filter(
                state__in=(
                    "writing",
                    "stored",
                    "reserved",
                    "staging",
                    "native",
                    "quarantined",
                )
            )
        count = issues = 0
        for row in rows.iterator(chunk_size=100):
            count += 1
            try:
                result = inspect_upload(row, verify=action != "inspect")
            except Exception as exc:
                # Storage errors can include signed URLs, credentials or internal paths.
                result = dict(
                    token=str(row.pk),
                    state=row.state,
                    content="unavailable",
                    error=type(exc).__name__,
                )
            if apply:
                if result.get("content") != "verified" or (
                    result.get("action") != "candidate" and row.state != "published"
                ):
                    self.stdout.write(json.dumps(result))
                    raise CommandError("Upload cannot be recovered")
                policy = getattr(settings, "STOREROOM_AUTHORIZE_RECOVERY", None)
                if isinstance(policy, str):
                    policy = import_string(policy)
                if not callable(policy):
                    raise CommandError("Configure STOREROOM_AUTHORIZE_RECOVERY")
                try:
                    revision = finalize(tenant, row.pk, authorize=policy)
                except (Conflict, Unverified, PermissionError) as exc:
                    raise CommandError(
                        f"Recovery refused: {type(exc).__name__}"
                    ) from None
                except Exception as exc:
                    raise CommandError(
                        f"Recovery unavailable: {type(exc).__name__}"
                    ) from None
                result.update(
                    state="published",
                    action="confirmed",
                    revision=revision.number,
                    head=revision.document.head,
                )
            if result.get("content") in (
                "pending_locator",
                "missing",
                "mismatch",
                "unavailable",
                "quarantined",
            ):
                issues += 1
            self.stdout.write(json.dumps(result))
        if token and not count:
            raise CommandError("No matching upload")
        if issues:
            raise CommandError(f"{issues} upload(s) could not be verified")
