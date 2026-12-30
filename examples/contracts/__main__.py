"""Run a disposable contract desk with two tenants and an interrupted delivery."""

import json
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import django
from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management import call_command


def main():
    with TemporaryDirectory() as root:
        settings.configure(
            SECRET_KEY="disposable",
            INSTALLED_APPS=["storeroom", "examples.contracts"],
            DATABASES={
                "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}
            },
            STORAGES={
                alias: {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": str(Path(root) / alias)},
                }
                for alias in ("default", "backup")
            },
            STOREROOM_QUOTAS=True,
            STOREROOM_OUTBOX=True,
        )
        django.setup()
        from storeroom import api, documents, lifecycle, workers
        from storeroom.models import Document, Quota

        from .models import Contract

        call_command("migrate", verbosity=0)
        tenant = "north"
        Quota.objects.create(tenant=tenant, limit=1048576)

        def allowed(doc, intent):
            return doc.tenant == tenant and doc.key in {"agreement", "scan"}

        doc = Document.objects.create(tenant=tenant, key="agreement")
        contract = Contract.objects.create(tenant=tenant, agreement=doc)
        Document.objects.create(tenant="south", key="agreement")
        signed = contract.agreement.publish(
            BytesIO(b"signed"), expected=0, request="sign", authorize=allowed
        )
        contract.agreement.publish(
            BytesIO(b"corrected"), expected=1, request="correct", authorize=allowed
        )
        scan = api.publish(
            tenant,
            "scan",
            BytesIO(b"scan"),
            expected=0,
            request="scan",
            authorize=allowed,
        )
        contract.evidence.add(scan.document)
        lifecycle.hold(tenant, signed.upload_id, "review", "operator")
        lifecycle.replicate(tenant, signed.upload_id, "backup")
        # Delete only the synthetic file under this process's temporary root.
        default_storage.delete(signed.upload.name)
        repaired = list(workers.reconcile(tenant, apply=True))
        received = []
        deliveries = workers.dispatch(tenant, received.append)
        if (
            documents.read_bytes(tenant, "agreement", 1) != b"signed"
            or len(received) != 3
            or not any(item["action"] == "repaired" for item in repaired)
        ):
            raise RuntimeError("Recovery drill failed")
        print(
            json.dumps(
                {
                    "revisions": doc.history().count(),
                    "attachments": contract.evidence.count(),
                    "deliveries": deliveries,
                    "restored": True,
                    "metrics": workers.metrics(tenant),
                }
            )
        )


if __name__ == "__main__":
    main()
