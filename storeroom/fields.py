"""Explicit document relations. No storage side effects on model save."""

from django import forms
from django.core.exceptions import ValidationError
from django.db import models

from .models import Document


class DocumentSelect(forms.Select):
    def create_option(self, name, value, label, *args, **kwargs):
        instance = getattr(value, "instance", None)
        if instance is not None:
            label = f"{instance.key} (revision {instance.head})"
        return super().create_option(name, value, label, *args, **kwargs)


class DocumentField(models.ForeignKey):
    def __init__(
        self,
        to="storeroom.Document",
        on_delete=models.PROTECT,
        *,
        tenant_field="tenant",
        **kwargs,
    ):
        self.tenant_field = tenant_field
        kwargs.setdefault("related_name", "+")
        super().__init__(to, on_delete=on_delete, **kwargs)

    def publish(self, instance, source, **kwargs):
        """Publish through a tenant-checked existing relation."""
        doc = getattr(instance, self.name)
        if doc.tenant != getattr(instance, self.tenant_field):
            raise ValidationError("Document outside tenant")
        return doc.publish(source, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if self.tenant_field != "tenant":
            kwargs["tenant_field"] = self.tenant_field
        return name, path, args, kwargs

    def pre_save(self, model_instance, add):
        value = super().pre_save(model_instance, add)
        if (
            value is not None
            and not Document.objects.filter(
                pk=value, tenant=getattr(model_instance, self.tenant_field)
            ).exists()
        ):
            raise ValidationError("Document outside tenant")
        return value

    def formfield(self, **kwargs):
        kwargs.setdefault("widget", DocumentSelect)
        result = super().formfield(**kwargs)
        result.queryset = Document.objects.none()
        return result


class DocumentCollectionField(models.ManyToManyField):
    def contribute_to_class(self, cls, name, **kwargs):
        super().contribute_to_class(cls, name, **kwargs)
        if not cls._meta.abstract:
            models.signals.m2m_changed.connect(
                self._guard, sender=self.remote_field.through
            )

    def _guard(self, sender, instance, action, reverse, pk_set, model, using, **kwargs):
        if action == "pre_add" and pk_set:
            if model._base_manager.using(using).filter(
                pk__in=pk_set, tenant=instance.tenant
            ).count() != len(pk_set):
                raise ValidationError("Collection outside tenant")

    def __init__(self, to="storeroom.Document", **kwargs):
        kwargs.setdefault("related_name", "+")
        super().__init__(to, **kwargs)

    def formfield(self, **kwargs):
        result = super().formfield(**kwargs)
        result.queryset = Document.objects.none()
        result.label_from_instance = lambda obj: obj.key
        return result


def scope_form(form, tenant, *, allowed):
    """Use the caller's permission-filtered document queryset."""
    for name, field in form.fields.items():
        if form._meta.fields is None or name in form._meta.fields:
            if (
                isinstance(field, forms.ModelChoiceField)
                and field.queryset.model is Document
            ):
                field.queryset = allowed.filter(tenant=tenant)
    return form


class DocumentAdminMixin:
    def storeroom_documents(self, request):
        return Document.objects.none()

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        field = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if isinstance(db_field, DocumentField) and field is not None:
            field.queryset = self.storeroom_documents(request)
        return field

    def formfield_for_manytomany(self, db_field, request, **kwargs):
        field = super().formfield_for_manytomany(db_field, request, **kwargs)
        if isinstance(db_field, DocumentCollectionField) and field is not None:
            field.queryset = self.storeroom_documents(request)
        return field
