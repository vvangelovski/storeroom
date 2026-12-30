from django.urls import path

from .downloads import download

app_name = "storeroom"
urlpatterns = [path("<str:token>/", download, name="download")]
