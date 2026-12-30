from io import BytesIO

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.forms import modelform_factory
from django.test import TransactionTestCase

from examples.contracts.models import Contract
from storeroom import api
from storeroom.fields import scope_form
from storeroom.models import Document


def allow(*args):
    return True


class Fields(TransactionTestCase):
    def test_contract(self):
        first = Document.objects.create(tenant="shop", key="contract")
        second = Document.objects.create(tenant="other", key="other")
        with self.assertRaises(ValidationError):
            Contract.objects.create(tenant="shop", agreement=second)
        factory = modelform_factory(Contract, fields=["agreement", "evidence"])
        self.assertFalse(factory({"agreement": first.pk}).is_valid())

        def form(other):
            return scope_form(
                factory(
                    {"agreement": first.pk, "evidence": [other.pk]},
                    instance=Contract(tenant="shop"),
                ),
                "shop",
                allowed=Document.objects.all(),
            )

        self.assertFalse(form(second).is_valid())
        valid = form(first)
        self.assertTrue(valid.is_valid(), valid.errors)
        obj = valid.save()
        with self.assertRaises(ValidationError):
            obj.evidence.add(second)
        self.assertEqual(list(obj.evidence.values_list("pk", flat=True)), [first.pk])
        obj.legacy.save("old.txt", ContentFile(b"old"))
        opts = dict(
            tenant="shop",
            key="contract",
            expected=0,
            request="import",
            authorize=allow,
        )
        self.assertEqual(api.import_file(obj.legacy, **opts)["size"], 3)
        rev = api.import_file(obj.legacy, **opts, apply=True)
        self.assertEqual(api.import_file(obj.legacy, **opts, apply=True), rev)
        obj.agreement.publish(
            BytesIO(b"new"), expected=1, request="new", authorize=allow
        )
        self.assertEqual(obj.agreement.history().count(), 2)
        with obj.agreement.open(1) as stream:
            self.assertEqual(stream.read(), b"old")
        self.assertTrue(obj.legacy.storage.exists(obj.legacy.name))

    async def test_async(self):
        await api.apublish(
            "shop", "doc", BytesIO(b"abc"), request="1", expected=0, authorize=allow
        )
        self.assertEqual(
            [data async for data in api.chunks("shop", "doc", 1, size=2)], [b"ab", b"c"]
        )

    def test_permission_denied_rollback(self):
        with self.assertRaises(PermissionError):
            api.publish(
                "shop",
                "private",
                BytesIO(b"test"),
                request="1",
                expected=0,
                authorize=lambda *_: False,
            )
        self.assertFalse(Document.objects.exists())

    def test_admin_scope(self):
        from django.contrib.admin import AdminSite, ModelAdmin
        from django.test import RequestFactory

        from storeroom.fields import DocumentAdminMixin

        class Admin(DocumentAdminMixin, ModelAdmin):
            def storeroom_documents(self, request):
                return Document.objects.filter(tenant=request.tenant)

        allowed = Document.objects.create(tenant="shop", key="private")
        Document.objects.create(tenant="other", key="other")
        admin = Admin(Contract, AdminSite())
        request = RequestFactory().get("/")
        request.tenant = "shop"
        for name in ("agreement", "evidence"):
            field = admin.formfield_for_dbfield(Contract._meta.get_field(name), request)
            self.assertEqual(list(field.queryset), [allowed])
