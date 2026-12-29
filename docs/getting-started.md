# Your first signed revision

From a checkout in a fresh Python 3.12 virtual environment, run
`python -m pip install .` and `python -I ci/tutorial.py`. The runner executes
these Python blocks in order with a temporary directory and SQLite.

## Create an isolated application

```python
from tempfile import TemporaryDirectory
from hashlib import sha256
import django
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management import call_command

files = TemporaryDirectory()
settings.configure(SECRET_KEY="trial", INSTALLED_APPS=["storeroom"],
                   MEDIA_ROOT=files.name,
                   DATABASES={"default": {"ENGINE":"django.db.backends.sqlite3",
                                           "NAME":":memory:"}})
django.setup()
call_command("migrate", verbosity=0)
```

## Reserve, write and publish

Use a stable request ID and an expected head. Reserve and write outside
the business transaction. In a real app check current permission before
each action and again in the authorization callback.

```python
from storeroom import documents, lifecycle

def store(data, expected):
    intent = documents.reserve(tenant="north", key="agreement",
        request=f"sign-{expected}", expected=expected, size=len(data),
        filename="agreement.pdf", content_type="application/pdf", author="staff:1",
        digest=sha256(data).hexdigest())
    if intent.state == "reserved":
        documents.write("north", intent.pk, ContentFile(data))
    return documents.finalize("north", intent.pk,
        authorize=lambda doc, row: doc.tenant == "north" and doc.key == "agreement")

signed = store(b"signed", 0)
assert signed.upload.author == "staff:1"
assert store(b"signed", 0).pk == signed.pk
assert store(b"corrected", 1).number == 2
```

## Read the exact revision and test a hold

```python
with documents.open_revision("north", "agreement", signed.number) as snapshot:
    assert snapshot.read() == b"signed"
lifecycle.hold("north", signed.upload_id, "review-9", "operator")
try:
    lifecycle.withdraw("north", signed.upload_id, "operator", apply=True)
except documents.Conflict:
    pass
else:
    raise AssertionError("Hold was ignored")
call_command("storeroom", "verify", tenant="north")
files.cleanup()
print("Verified two revisions and blocked withdrawal")
```

For an existing app add storeroom to INSTALLED_APPS, use private storage
and migrate. See [recovery](recovery.md) and [operations](operations.md).
