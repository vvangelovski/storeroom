"""Only the local adapter call shapes used by this experiment. No SDK clients."""

from io import BytesIO
from types import SimpleNamespace as NS

from django.core.files.base import ContentFile
from django.core.files.storage import Storage

from .model import Store


class RemoteError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}
        super().__init__(code)


class Absent(Exception):
    pass


class Memory(Storage):
    gzip = False
    bucket_name = "fixture"
    exceptions = NS(ClientError=RemoteError)
    version_prefix = ""
    wrong_identity = False
    lock = None
    lose_lock = False
    lose_complete = False
    part = None
    completed = False

    def __init__(self):
        self.log = Store()
        self.client = self.bucket = self
        self.connection = NS(meta=NS(client=self))
        self.calls = []

    def _normalize_name(self, name):
        return name

    _get_valid_path = _normalize_name

    def exists(self, name):
        return name in self.log.history

    def _open(self, name, mode="rb"):
        return ContentFile(self.log.get(name))

    def _save(self, name, content):
        data = content.read()
        self.calls.append((name, data))
        self.log.put(name, data)
        return name

    def head_object(self, *, Bucket, Key):
        if not self.exists(Key):
            raise RemoteError("404")
        return {"VersionId": self.version_prefix + str(len(self.log.history[Key]))}

    def get_object(self, *, Bucket, Key, VersionId, Range=None):
        try:
            data = self.log.get(Key, int(VersionId.removeprefix(self.version_prefix)))
        except FileNotFoundError as e:
            raise RemoteError("NoSuchVersion") from e
        result = {"VersionId": "2" if self.wrong_identity else VersionId}
        if Range:
            a, b = map(int, Range[6:].split("-"))
            result["ContentRange"] = f"bytes {a}-{b}/{len(data)}"
            data = data[a : b + 1]
        return dict(result, ContentLength=len(data), Body=BytesIO(data))

    def get_blob(self, name, generation=None):
        try:
            data = self.log.get(name, generation)
        except FileNotFoundError:
            return None
        identity = generation or len(self.log.history[name])
        if self.wrong_identity:
            identity = 2
        return NS(generation=identity, open=lambda *a, **kw: BytesIO(data))

    def get_blob_client(self, name, version_id=None):
        def properties():
            return NS(version_id=str(len(self.log.history[name])))

        def download(*, max_concurrency):
            assert max_concurrency == 1
            try:
                stream = BytesIO(
                    self.log.get(name, 2 if self.wrong_identity else int(version_id))
                )
            except FileNotFoundError as e:
                raise Absent from e
            stream.properties = NS(
                version_id="2" if self.wrong_identity else version_id
            )
            return stream

        return NS(get_blob_properties=properties, download_blob=download)

    def get_object_retention(self, **kwargs):
        return (
            {"Retention": {"Mode": "COMPLIANCE", "RetainUntilDate": self.lock}}
            if self.lock
            else {}
        )

    def put_object_retention(self, *, Retention, **kwargs):
        self.lock = Retention["RetainUntilDate"]
        if self.lose_lock:
            self.lose_lock = False
            raise TimeoutError

    def get_bucket_versioning(self, **kwargs):
        return {"Status": "Enabled"}

    def create_multipart_upload(self, *, ContentType, **kwargs):
        self.mime = ContentType
        return {"UploadId": "u"}

    def upload_part(self, *, Body, PartNumber, UploadId, **kwargs):
        assert PartNumber == 1 and UploadId == "u"
        self.part = Body
        return {"ETag": "tag"}

    def get_paginator(self, method):
        assert method == "list_parts"
        return self

    def paginate(self, **kwargs):
        if self.completed:
            raise RemoteError("NoSuchUpload")
        if not self.part:
            return []
        return [{"Parts": [dict(PartNumber=1, Size=len(self.part), ETag="tag")]}]

    def complete_multipart_upload(self, *, Key, MultipartUpload, **kwargs):
        assert MultipartUpload == {"Parts": [dict(PartNumber=1, ETag="tag")]}
        version = self.log.put(Key, self.part)
        self.completed = True
        if self.lose_complete:
            raise TimeoutError
        return {"VersionId": str(version)}
