"""Private, synthetic migration lab. Each command starts a new Django process."""

import argparse
import json
from hashlib import sha256
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command


class Interrupt(StringIO):
    def write(self, text):
        raise SystemExit("Injected interruption before first receipt. Replay apply.")


def attachment(root):
    from storeroom import documents

    path = root / "delivery.txt"
    data = path.read_bytes()

    # This explicit mapping stands in for the owner's access decision.
    def allowed(doc, row):
        return doc.tenant == "north" and doc.key == "delivery:17"

    row = documents.reserve(
        tenant="north",
        key="delivery:17",
        request="attachment-v1",
        expected=0,
        size=len(data),
        digest=sha256(data).hexdigest(),
        filename=path.name,
        authorize=allowed,
    )
    if row.state == "reserved":
        fixture = SimpleNamespace(
            is_deleted=False,
            is_upload_completed=True,
            file=ContentFile(data, name=path.name),
        )
        documents.import_attachment("north", row.pk, fixture)
    rev = documents.finalize("north", row.pk, authorize=allowed)
    with rev.document.open(rev.number) as copy:
        if copy.read() != data or path.read_bytes() != data:
            raise SystemExit("Delivery mismatch")
    print("north delivery:17 verified", rev.number)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "action",
        choices=(
            "init",
            "preview",
            "interrupt",
            "apply",
            "verify",
            "legacy",
            "attachment",
        ),
    )
    args = parser.parse_args()
    root = args.root.absolute()
    action = args.action
    db = root / "lab.sqlite3"
    if action == "init":
        root.mkdir(mode=0o700)
    elif not db.is_file() or not (root / "delivery.txt").is_file():
        raise SystemExit("Use the initialized lab directory")
    settings.configure(
        SECRET_KEY="disposable",
        INSTALLED_APPS=["storeroom", "examples.contracts"],
        MEDIA_ROOT=str(root / "private"),
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": db}},
    )
    django.setup()
    from examples.contracts.models import Contract
    from storeroom.models import Document

    if action == "init":
        call_command("migrate", verbosity=0)
        for tenant, lot in (("north", 31), ("north", 42), ("south", 31)):
            agreement = Document.objects.create(tenant=tenant, key=f"lot-{lot}")
            obj = Contract(tenant=tenant, agreement=agreement)
            obj.legacy.save(
                f"{tenant}/{lot}/order.txt",
                ContentFile(f"{tenant} lot {lot}\n".encode()),
            )
        (root / "delivery.txt").write_bytes(b"17 crates received\n")
        print("3 legacy orders ready")
    elif action == "legacy":
        for obj in Contract.objects.order_by("pk"):
            with obj.legacy.open("rb") as stream:
                print(stream.read().decode().strip())
    elif action == "attachment":
        attachment(root)
    else:
        for tenant in ("north", "south"):
            out = Interrupt() if action == "interrupt" else StringIO()
            call_command(
                "storeroom_import",
                "contracts.Contract",
                "legacy",
                tenant=tenant,
                apply=action in ("apply", "interrupt"),
                verify=action == "verify",
                stdout=out,
            )
            for line in out.getvalue().splitlines():
                print(json.dumps(json.loads(line), sort_keys=True))


if __name__ == "__main__":
    main()
