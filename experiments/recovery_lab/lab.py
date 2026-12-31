"""Dedicated offline interpreter only. All paths supplied by the temporary fixture."""

from contextlib import contextmanager
from unittest.mock import patch

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import OperationalError, connection


class Disk(FileSystemStorage):
    fault = ""
    hook = None
    locked = None

    def _save(self, name, content):
        mode, self.fault = self.fault, ""
        if mode == "before":
            raise OSError("before")
        if mode == "rename":
            name += "_alternate"
        if mode == "partial":
            from django.core.files.base import ContentFile

            content = ContentFile(content.read(1))
        actual = super()._save(name, content)
        hook, self.hook = self.hook, None
        if hook:
            hook()
        if mode in ("partial", "lost"):
            raise OSError(mode)
        return actual

    def _open(self, name, mode="rb"):
        stream = super()._open(name, mode)
        hook, self.on_read = getattr(self, "on_read", None), None
        if hook:
            try:
                hook()
            except BaseException:
                stream.close()
                raise
        return stream

    # Only for a single immutable write in the lock experiment.
    def latest(self, name):
        assert self.exists(name)
        return "v1"

    def read(self, name, version):
        assert version == "v1"
        return self.open(name)

    def retention(self, name, version):
        assert version == "v1"
        return self.locked

    def protect(self, name, version, until):
        assert version == "v1"
        self.locked = until


def setup(root):
    import django

    settings.configure(
        INSTALLED_APPS=["storeroom"],
        USE_TZ=True,
        SECRET_KEY="synthetic",
        DEFAULT_AUTO_FIELD="django.db.models.BigAutoField",
        DATABASES={
            "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": root / "lab.db"}
        },
        STORAGES={
            a: {"BACKEND": __name__ + ".Disk", "OPTIONS": {"location": str(root / a)}}
            for a in ("default", "backup")
        },
        STOREROOM_OUTBOX=True,
    )
    django.setup()


@contextmanager
def cut_commit(after=False, nth=1):
    commit = connection.commit

    def interrupt():
        nonlocal nth
        nth -= 1
        if nth:
            return commit()
        if after:
            commit()
        raise OperationalError("reply" if after else "commit")

    with patch.object(connection, "commit", interrupt):
        yield


@contextmanager
def cut_sql(fragment):
    def execute(run, sql, params, many, context):
        if fragment in sql:
            raise OperationalError("statement")
        return run(sql, params, many, context)

    with connection.execute_wrapper(execute):
        yield
