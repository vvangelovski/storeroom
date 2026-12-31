"""Offline successor to the historical, single-lock provider fixture."""

from datetime import datetime

from experiments.provider_lab.fake import Memory


class ScopedMemory(Memory):
    def __init__(self):
        super().__init__()
        self.deadlines: dict[tuple[str, str, str], datetime] = {}

    def get_object_retention(self, *, Bucket, Key, VersionId):
        until = self.deadlines.get((Bucket, Key, VersionId))
        if until is None:
            return {}
        return {"Retention": {"Mode": "COMPLIANCE", "RetainUntilDate": until}}

    def put_object_retention(self, *, Bucket, Key, VersionId, Retention):
        target = Bucket, Key, VersionId
        until = Retention["RetainUntilDate"]
        if Retention["Mode"] != "COMPLIANCE" or until < self.deadlines.get(
            target, until
        ):
            raise ValueError("Invalid fixture retention")
        self.deadlines[target] = until
        if self.lose_lock:
            self.lose_lock = False
            raise TimeoutError
