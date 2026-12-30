"""Read-only tenant dashboard for a Django AdminSite or Backroom site."""

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import render
from django.urls import path

from ..models import Upload
from ..workers import metrics


class StoreroomMixin:
    def storeroom_tenant(self, request):
        return None

    def get_urls(self):
        return [
            path(
                "storeroom/uploads/",
                self.admin_view(self.storeroom_uploads),
                name="storeroom_uploads",
            )
        ] + super().get_urls()

    def storeroom_uploads(self, request):
        tenant = self.storeroom_tenant(request)
        if not tenant or not request.user.has_perm("storeroom.view_upload"):
            raise PermissionDenied
        rows = Upload.objects.filter(document__tenant=tenant).order_by("-created", "pk")
        state = request.GET.get("state")
        if state:
            rows = rows.filter(state=state)
        return render(
            request,
            "storeroom/operations.html",
            {
                **self.each_context(request),
                "title": "Document uploads",
                "metrics": metrics(tenant),
                "page": Paginator(rows, 50).get_page(request.GET.get("page")),
                "state": state or "",
            },
        )
