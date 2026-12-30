"""Benchmark only in servers.sh's disposable PostgreSQL cluster."""

import os
from tempfile import TemporaryDirectory
from uuid import uuid4

import django
from django.conf import settings
from django.db import connection

from experiments.m40.bench import measure


def run():
    with TemporaryDirectory() as root:
        settings.configure(
            SECRET_KEY="trial",
            MEDIA_ROOT=root,
            INSTALLED_APPS=[
                "django.contrib.auth",
                "django.contrib.contenttypes",
                "attachments_framework",
                "storeroom",
            ],
            DATABASES={
                "default": {
                    "ENGINE": "django.db.backends.postgresql",
                    "HOST": "127.0.0.1",
                    "PORT": os.environ["STOREROOM_PG"],
                    "NAME": "postgres",
                    "USER": "postgres",
                    "PASSWORD": os.environ["POSTGRES_PASSWORD"],
                    "TEST": {"NAME": "bench_" + uuid4().hex},
                }
            },
        )
        django.setup()
        connection.creation.create_test_db(verbosity=0, autoclobber=False)
        try:
            measure(extended=True)
        finally:
            connection.creation.destroy_test_db("postgres", verbosity=0)


if __name__ == "__main__":
    run()
