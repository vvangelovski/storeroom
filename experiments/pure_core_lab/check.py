"""Each mode runs in a fresh interpreter, with only the selected source tree."""

import sqlite3
import sys
from importlib import import_module
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest import TestCase

check = TestCase()
mode, folder = sys.argv[1:]
base = Path(folder)
sys.path.insert(0, str(base))


def load(module: str) -> Any:
    return import_module("storeroom." + module)


class Guard:
    def find_spec(self, fullname: str, *args: Any) -> None:
        if fullname.split(".")[0] not in sys.stdlib_module_names | {
            "storeroom",
            "_io",
            "_frozen_importlib_external",
        }:
            raise RuntimeError("leak " + fullname)


guard = Guard()
if mode == "pure":
    assert (
        sys.flags.no_site
        and sys.flags.isolated
        and not any("site-packages" in p for p in sys.path)
    )
    sys.meta_path.insert(0, guard)
    with check.assertRaisesRegex(RuntimeError, "leak django"):
        load("models")
    with check.assertRaisesRegex(RuntimeError, "leak slatedb"):
        import_module("slatedb")
    assert "django" not in sys.modules

staged = mode != "baseline"
origin = import_module("storeroom").__file__
assert origin and Path(origin).parent == base / "storeroom"
outbox = load("outbox")
assert outbox.publication_key(
    "unit", {"type": "revision.published", "tenant": "a", "token": "t"}
) == ("unit", "a", "revision.published", "t")
load("evidence")
if staged:
    c = load("core")
    assert outbox.publication_key is load("core.outbox").publication_key
else:
    c = import_module("reference")
assert "django" not in sys.modules
denied: set[str] = set()


def policy(t: str, k: str, action: str, n: int) -> bool:
    return action not in denied


if mode != "pure":
    django = import_module("django")
    settings = import_module("django.conf").settings
    assert not settings.configured
    load("core" if staged else "evidence")
    assert not settings.configured
    settings.configure(
        INSTALLED_APPS=["storeroom", "examples.contracts"],
        SECRET_KEY="lab",
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        MEDIA_ROOT=str(base / "media"),
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": base / "db"}
        },
        USE_TZ=True,
    )
    django.setup()
    call = import_module("django.core.management").call_command
    call("migrate", "storeroom", "0010", verbosity=0)
    models = load("models")
    models.Document.objects.create(tenant="legacy", key="old")
    call("migrate", verbosity=0)
    connection = import_module("django.db").connection
    connection.close()
    assert models.Document.objects.get(tenant="legacy").head == 0
    assert models.PendingCopy.objects.count() == 0
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT type,name,sql FROM sqlite_master WHERE name LIKE 'storeroom_%' ORDER BY type,name"
        )
        schema = cursor.fetchall()
    assert len(schema) >= 11
    commands = import_module("django.core.management").get_commands()
    assert all(
        commands["storeroom" + suffix] == "storeroom"
        for suffix in ("", "_worker", "_import", "_move", "_maintenance")
    )
    import inspect

    modules = [
        load(name)
        for name in ("api", "documents", "fields", "models", "workers", "outbox")
    ]
    public = [
        (m.__name__, k, str(inspect.signature(v)))
        for m in modules
        for k, v in vars(m).items()
        if not k.startswith("_") and inspect.isfunction(v)
    ]
    (base / "contract").write_text(repr((schema, sorted(public))))
    call("makemigrations", "storeroom", check=True, dry_run=True, verbosity=0)
    call("check", verbosity=0)
    assert models.Document._meta.app_label == "storeroom"
    fields = load("fields")
    field = fields.DocumentField(tenant_field="owner")
    path = field.deconstruct()
    assert (
        path[1] == "storeroom.fields.DocumentField"
        and path[3]["tenant_field"] == "owner"
    )
    assert (
        fields.DocumentCollectionField().deconstruct()[1]
        == "storeroom.fields.DocumentCollectionField"
    )
    api, d = load("api"), load("documents")
    assert load("workers").publication_key is outbox.publication_key
    for module in ["urls", "ui", "contrib.rest", "downloads", "apps"]:
        load(module)
    print(mode, django.get_version(), "0010 -> 0011, reopen, fields, legacy imports")


class Adapter:
    def allow(self, doc: Any, row: Any) -> bool:
        return policy(doc.tenant, doc.key, "write", row.expected)

    def publish(self, t: str, k: str, request: str, expected: int, data: bytes) -> int:
        try:
            return int(
                api.publish(
                    t,
                    k,
                    BytesIO(data),
                    request=request,
                    expected=expected,
                    authorize=self.allow,
                ).number
            )
        except d.Conflict as exc:
            raise c.Conflict from exc

    def read(self, t: str, k: str, n: int) -> bytes:
        if not policy(t, k, "read", n):
            raise PermissionError
        try:
            return bytes(d.read_bytes(t, k, n))
        except models.Revision.DoesNotExist as exc:
            raise LookupError from exc
        except d.Unverified as exc:
            raise c.Unverified from exc

    def restore(self, t: str, k: str, request: str, expected: int, n: int) -> int:
        if not policy(t, k, "read", n):
            raise PermissionError
        rev = models.Revision.objects.get(document__tenant=t, document__key=k, number=n)
        try:
            return int(
                api.restore(
                    rev, request=request, expected=expected, authorize=self.allow
                ).number
            )
        except d.Conflict as exc:
            raise c.Conflict from exc
        except d.Unverified as exc:
            raise c.Unverified from exc

    def history(self, t: str, k: str) -> list[int]:
        if not policy(t, k, "list", 0):
            raise PermissionError
        return list(
            models.Document.objects.get(tenant=t, key=k)
            .history()
            .values_list("number", flat=True)
        )


pure = mode == "pure"
store: Any = c.Archive(base / "db", policy) if pure else Adapter()
assert c.fuzzweave(store) == b"AA"
t, k = "lab", "Fuzzweave/case-7"
assert store.publish(t, k, "seed", 0, b"AA") == 1
assert store.restore(t, k, "recover", 2, 1) == 3
with check.assertRaises(c.Conflict):
    store.publish(t, k, "recover", 2, b"AA")
with check.assertRaises(c.Conflict):
    store.publish(t, k, "seed", 3, b"AA")
assert store.publish(t, "distinct", "seed", 0, b"AA") == 1
with check.assertRaises(c.Conflict):
    store.restore(t, k, "recover", 2, 3)
with check.assertRaises(c.Conflict):
    store.publish(t, k, "seed", 0, b"AB")
with check.assertRaises(c.Conflict):
    store.publish(t, k, "stale", 0, b"AA")
with check.assertRaises(ValueError):
    store.publish(" ", k, "bad", 0, b"")
with check.assertRaises(LookupError):
    store.read("other", k, 1)
assert store.publish("other", k, "seed", 0, b"B") == 1
denied.add("write")
with check.assertRaises(PermissionError):
    store.publish(t, k, "seed", 0, b"AA")
denied.clear()
denied.add("read")
with check.assertRaises(PermissionError):
    store.restore(t, k, "denied", 3, 1)
denied.clear()
assert store.history(t, k) == [3, 2, 1]
assert [store.read(t, k, n) for n in (1, 2, 3)] == [b"AA", b"A", b"AA"]
if pure:
    db = store.db
    db.execute(
        "CREATE TRIGGER cut AFTER INSERT ON revisions BEGIN SELECT RAISE(ABORT,'cut'); END"
    )
    with check.assertRaises(sqlite3.IntegrityError):
        store.publish(t, k, "cut", 3, b"X")
    db.execute("DROP TRIGGER cut")
    db.close()
    store = c.Archive(base / "db", policy)
else:
    from unittest.mock import patch

    with (
        patch.object(
            models.Revision.objects, "create", side_effect=RuntimeError("cut")
        ),
        check.assertRaisesRegex(RuntimeError, "cut"),
    ):
        store.publish(t, k, "cut", 3, b"X")
    assert models.Upload.objects.get(request="cut").state == "stored"
    connection.close()
assert store.history(t, k) == [3, 2, 1]
assert store.publish(t, k, "cut", 3, b"X") == 4
if pure:
    with store.db:
        store.db.execute(
            "UPDATE revisions SET data=? WHERE tenant=? AND name=? AND n=1",
            (b"ZZ", t, k),
        )
else:
    row = models.Upload.objects.get(document__tenant=t, document__key=k, request="seed")
    (base / "media" / row.name).write_bytes(b"ZZ")
with check.assertRaises(c.Unverified):
    store.read(t, k, 1)
with check.assertRaises(c.Unverified):
    store.restore(t, k, "bad", 4, 1)
assert store.read("other", k, 1) == b"B"
assert store.read(t, "distinct", 1) == b"AA"
assert store.history(t, k) == [4, 3, 2, 1]
if pure:
    store.db.close()
else:
    connection.close()
print(
    mode,
    "Fuzzweave 1 2 3 rollback retry 4, integrity, authorization, conflicts and isolation OK",
)
