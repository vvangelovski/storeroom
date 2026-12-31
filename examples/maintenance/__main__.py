import os
from base64 import b64decode

import django
from django.core.files.storage import default_storage
from django.core.management import call_command


def main():
    os.environ["DJANGO_SETTINGS_MODULE"] = "examples.demo"
    django.setup()
    from storeroom import lifecycle, maintenance
    from storeroom.models import Document

    from .models import Equipment

    call_command("migrate", verbosity=0)
    photos = Document.objects.create(tenant="plant", key="pump-17")
    pump = Equipment.objects.create(tenant="plant", photos=photos)
    data = b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )

    def allow(doc, row):
        return doc.pk == photos.pk and doc.tenant == "plant"

    pump.sync("phone:1", data, 0, authorize=allow, disconnect=True)
    first = pump.sync("phone:1", data, 0, authorize=allow)
    pump.sync("phone:2", data, 1, authorize=allow)
    replica = lifecycle.replicate("plant", first.upload_id, "backup")
    default_storage.delete(first.upload.name)
    maintenance.repair("plant", first.upload_id, replica.pk, apply=True)
    with photos.open(1) as stream:
        if stream.read() != data or photos.history().count() != 2:
            raise RuntimeError
    print("Pump 17 • two photo records • first photo repaired")


if __name__ == "__main__":
    main()
