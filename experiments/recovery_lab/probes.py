"""Run explicitly through run.py in a dedicated interpreter."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import count
from uuid import UUID

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import storages
from django.db import OperationalError, connection
from django.test import override_settings
from hypothesis import given, settings
from hypothesis import strategies as st

from storeroom import documents as d
from storeroom import lifecycle as life
from storeroom import maintenance as ops
from storeroom import moves, multipart, workers
from storeroom.models import Document, Event, Move, Part, Replica, Revision, Upload
from storeroom.recovery import inspect_upload

from .lab import cut_commit, cut_sql
from .oracle import Journal

DATA = b"abc"
UNTIL = datetime(2099, 1, 1, tzinfo=UTC)


def allow(doc, row):
    return doc.tenant == "a" and row.request == "one"


@pytest.fixture(autouse=True)
def reset(tmp_path, monkeypatch):
    from django.conf import settings as config
    from django.core.management import call_command

    call_command("flush", interactive=False, verbosity=0)
    ids = count(1)

    def token():
        return UUID(int=next(ids))

    monkeypatch.setattr(Upload._meta.pk, "get_default", token)
    monkeypatch.setattr(life, "uuid4", token)
    with override_settings(
        STORAGES={
            a: {**spec, "OPTIONS": {"location": str(tmp_path / a)}}
            for a, spec in config.STORAGES.items()
        }
    ):
        yield
    connection.close()


def reserve(tenant="a", data=DATA):
    return d.reserve(
        tenant=tenant,
        key="k",
        request="one",
        expected=0,
        digest=sha256(data).hexdigest(),
        size=len(data),
    )


class Trial:
    def __init__(self, tenant="a", data=DATA):
        self.model = Journal(tenant, data)
        self.row = reserve(tenant, data)
        self.key = (tenant, self.row.pk)
        self.origin = ("default", self.row.name)
        self.disk = storages["default"]

    def write(self, mode=""):
        self.model.begin()
        self.disk.fault = mode
        d.write(*self.key, ContentFile(self.model.payload))
        self.model.receive(
            ("default", self.origin[1] + ("_alternate" if mode == "rename" else ""))
        )

    def publish(self, location=None):
        rev = d.finalize(
            *self.key, authorize=lambda doc, row: doc.tenant == self.model.tenant
        )
        self.model.publish(location or self.origin, self.model.payload)
        return rev.pk

    def compare(self, intact=True):
        m = self.model
        self.row.refresh_from_db()
        doc = Document.objects.get(tenant=m.tenant, key="k")
        assert self.row.document_id == doc.pk
        revs = Revision.objects.filter(document=doc)
        counts = (
            doc.head,
            revs.count(),
            Event.objects.filter(revision__document=doc).count(),
        )
        if m.published:
            assert revs.get(number=1).upload_id == self.row.pk
        actual = (self.row.storage, self.row.name)
        tracked = {actual, *self.row.replica_set.values_list("storage", "name")}
        try:
            visible = d.read_bytes(m.tenant, "k", 1)
        except Revision.DoesNotExist:
            assert not m.published or m.withdrawn
            visible = None
        except d.Unverified:
            assert not intact
            visible = None
        m.check(counts, tracked, actual, visible, intact)


def published():
    t = Trial()
    t.write()
    t.publish()
    t.compare()
    return t


@pytest.mark.parametrize("mode", ["before", "partial", "lost", "rename"])
def test_object(mode):
    t = Trial()
    if mode == "rename":
        t.write(mode)
        location = ("default", t.row.name + "_alternate")
    else:
        with pytest.raises(OSError, match=mode):
            t.write(mode)
        location = t.origin
    connection.close()
    with pytest.raises(d.Conflict):
        d.write(*t.key, ContentFile(DATA))
    t.compare()
    result = inspect_upload(t.row)
    assert result["content"] == {"before": "missing", "partial": "mismatch"}.get(
        mode, "verified"
    )
    if mode in ("partial", "before"):
        with pytest.raises(d.Unverified):
            t.publish()
        d.cancel(*t.key)
        t.model.cancelled = True
        with pytest.raises(d.Conflict):
            t.publish()
    else:
        assert t.publish(location) == t.publish(location)
    t.compare()


@pytest.mark.parametrize("fault", ["statement", "commit", "reply"])
def test_publication(fault):
    t = Trial()
    with pytest.raises(OSError, match="lost"):
        t.write("lost")
    context = (
        cut_sql('INSERT INTO "storeroom_event"')
        if fault == "statement"
        else cut_commit(fault == "reply")
    )
    with context, pytest.raises(OperationalError, match=fault):
        t.publish()
    connection.close()
    if fault == "reply":
        t.model.publish(t.origin, DATA)
    t.compare()
    with pytest.raises(PermissionError):
        d.finalize(*t.key, authorize=lambda *_: False)
    assert reserve().pk == t.row.pk
    assert t.publish() == t.publish()
    t.compare()


@pytest.mark.parametrize("rename", [False, True])
def test_save_metadata_failure(rename):
    t = Trial()
    fragment = 'SET "name"' if rename else 'SET "state" = %s, "version"'
    with cut_sql(fragment), pytest.raises(OperationalError, match="statement"):
        t.write("rename" if rename else "")
    connection.close()
    t.compare()
    assert t.row.state == "writing"
    if rename:
        assert t.disk.exists(t.row.name + "_alternate")
        assert list(ops.untracked("default")) == []
        with pytest.raises(d.MissingObject):
            t.publish()
    else:
        t.publish()
    t.compare()


def test_cancel_in_save():
    t = Trial()
    t.disk.hook = lambda: d.cancel(*t.key)
    t.write("rename")
    t.model.cancelled = True
    with pytest.raises(d.Conflict):
        t.publish()
    t.row.refresh_from_db()
    assert t.row.state == "cancelled" and t.row.name == t.origin[1]
    assert t.disk.exists(t.row.name + "_alternate")
    assert list(ops.untracked("default")) == []
    with pytest.raises(AssertionError, match="lost receipt"):
        t.compare()


@pytest.mark.parametrize("race", ["winner", "corrupt", "denied"])
def test_worker(race):
    t = published()
    other = Trial("b", b"xyz")
    other.write()
    other.publish()
    r = life.replicate(*t.key, "backup")
    dest = ("backup", r.name)
    t.model.receive(dest)
    t.disk.delete(t.row.name)
    t.compare(False)
    with pytest.raises(Upload.DoesNotExist):
        ops.repair("b", t.row.pk, r.pk, apply=True)
    with pytest.raises(Replica.DoesNotExist):
        life.promote(*other.key, r.pk, apply=True)
    assert next(workers.reconcile("a", limit=1))["action"] == "candidate"
    disk = storages["backup"]
    if race == "winner":

        def win():
            assert (
                next(workers.reconcile("a", apply=True, limit=1))["action"]
                == "repaired"
            )
            t.model.promote(dest, DATA)

        disk.on_read = win
        with pytest.raises(d.Conflict, match="healthy"):
            next(workers.reconcile("a", apply=True, limit=1))
        assert next(workers.reconcile("a", apply=True, limit=1))["action"] == "degraded"
        assert Replica.objects.count() == 2
    else:
        disk.delete(r.name)
        disk.save(r.name, ContentFile(b"bad"))
        with pytest.raises(d.Unverified):
            ops.repair(*t.key, r.pk, apply=True)
        assert (
            next(workers.reconcile("a", apply=True, limit=1))["action"]
            == "unrecoverable"
        )
        if race == "denied":

            def deny():
                raise PermissionError

            disk.on_read = deny
            with pytest.raises(PermissionError):
                next(workers.reconcile("a", apply=True, limit=1))
    other.compare()
    t.compare(race == "winner")


@pytest.mark.parametrize("protect", ["none", "hold", "retain"])
@pytest.mark.parametrize("missing", [True, False])
def test_collect(protect, missing):
    t = Trial()
    multipart.put(*t.key, 0, DATA, digest=t.row.digest, authorize=allow)
    t.model.begin()
    multipart.assemble(*t.key, authorize=allow)
    t.model.receive(t.origin)
    t.publish()
    if protect == "hold":
        life.hold(*t.key, "case", "staff")
        t.model.holds.add("case")
    if protect == "retain":
        life.retain(*t.key, UNTIL)
        t.model.retained = True
    if not t.model.can_withdraw():
        with pytest.raises(d.Conflict):
            life.withdraw(*t.key, "staff", apply=True)
    if missing:
        t.disk.delete(t.row.name)
    assert Part.objects.get().data == DATA
    with cut_commit(), pytest.raises(OperationalError, match="commit"):
        ops.collect(*t.key, age=timedelta(), apply=True)
    assert Part.objects.get().data == DATA
    assert ops.collect(*t.key, age=timedelta(), apply=True) == 1
    assert ops.collect(*t.key, age=timedelta(), apply=True) == 0
    assert not Part.objects.exists() and not Replica.objects.exists()
    assert ops.audit(*t.key)["primary"] == ("missing" if missing else "verified")
    t.compare(not missing)


@pytest.mark.parametrize("retry", [True, False])
def test_lock_gap(retry):
    with override_settings(STOREROOM_PROVIDERS={"default": lambda disk: disk}):
        t = published()
        with cut_commit(), pytest.raises(OperationalError, match="commit"):
            life.enforce(*t.key, UNTIL, apply=True)
        connection.close()
        assert life.enforce(*t.key, UNTIL) == UNTIL
        t.row.refresh_from_db()
        assert t.row.locked_until is t.row.retain_until is None
        if retry:
            life.enforce(*t.key, UNTIL, apply=True)
            t.model.retained = True
            with pytest.raises(d.Conflict):
                life.withdraw(*t.key, "staff", apply=True)
        else:
            assert t.model.can_withdraw()
            life.withdraw(*t.key, "staff", apply=True)
            t.model.withdrawn = True
        assert t.disk.exists(t.row.name)
        t.compare()


def test_move_lost_copy():
    t = published()
    step = moves.prepare(*t.key, "job", "backup")
    storages["backup"].fault = "lost"
    with pytest.raises(OSError, match="lost"):
        moves.advance("a", step.pk)
    assert Move.objects.get().state == "planned"
    (orphan,) = ops.untracked("backup")
    t.compare()
    assert moves.advance("a", step.pk) == "moved"
    assert list(ops.untracked("backup")) == [orphan]
    t.disk.delete(t.row.name)
    with pytest.raises(d.Unverified):
        moves.advance("a", step.pk, rollback=True)
    assert moves.advance("a", step.pk, inspect=True) == "moved"
    assert d.read_bytes("a", "k", 1) == DATA


@given(
    st.sampled_from(["visibility", "lost receipt", "head/revision/event", "placement"])
)
@settings(max_examples=4, derandomize=True, database=None)
def test_mutants(kind):
    m = Journal("a", DATA)
    p = ("default", "key")
    m.begin()
    m.receive(p)
    m.publish(p, DATA)
    m.check((1, 1, 1), {p}, p, DATA)
    with pytest.raises(AssertionError, match=kind):
        m.check(
            (1, 2, 1) if kind == "head/revision/event" else (1, 1, 1),
            set() if kind == "lost receipt" else {p},
            ("backup", "key") if kind == "placement" else p,
            b"xyz" if kind == "visibility" else DATA,
        )


@pytest.mark.parametrize("cut", ["reserve", "save", "publish"])
def test_stream_retry(cut):
    from storeroom import api

    def send(data=DATA):
        return api.publish(
            "a", "k", ContentFile(data), request="one", expected=0, authorize=allow
        )

    if cut == "save":
        storages["default"].fault = "lost"
        with pytest.raises(OSError, match="lost"):
            send()
    else:
        with (
            cut_commit(after=True, nth=1 if cut == "reserve" else 2),
            pytest.raises(OperationalError, match="reply"),
        ):
            send()
    connection.close()
    assert (
        Upload.objects.get().state
        == {"reserve": "reserved", "save": "writing", "publish": "published"}[cut]
    )
    with pytest.raises(d.Conflict):
        send(b"bad")
    assert send().pk == send().pk
    assert (
        Revision.objects.count() == Event.objects.count() == Upload.objects.count() == 1
    )
    assert d.read_bytes("a", "k", 1) == DATA


@pytest.mark.parametrize("move", [False, True])
def test_restore_retry(move):
    from storeroom import api

    t = published()

    def restore():
        return api.restore(
            Revision.objects.get(number=1),
            expected=1,
            request="again",
            authorize=lambda doc, row: doc.tenant == "a" and row.request == "again",
        )

    with cut_commit(after=True, nth=2), pytest.raises(OperationalError, match="reply"):
        restore()
    connection.close()
    original = Revision.objects.get(number=2)
    if move:
        replica = life.replicate(*t.key, "backup")
        life.promote(*t.key, replica.pk, apply=True)
        with pytest.raises(d.Conflict, match="different metadata"):
            restore()
    else:
        assert restore() == original
    assert (
        Revision.objects.count() == Event.objects.count() == Upload.objects.count() == 2
    )
    assert d.read_bytes("a", "k", 1) == d.read_bytes("a", "k", 2) == DATA


@pytest.mark.parametrize("retain", [False, True])
def test_hold_repair(retain, monkeypatch):
    t = published()
    m = t.model
    with monkeypatch.context() as broken:
        broken.setattr(d, "read_bytes", lambda *_: b"bad")
        with pytest.raises(AssertionError, match="visibility"):
            t.compare()
    for ref in ("first", "second"):
        life.hold(*t.key, ref, "staff")
        m.holds.add(ref)
    if retain:
        life.retain(*t.key, UNTIL)
        m.retained = True
    replica = life.replicate(*t.key, "backup")
    dest = ("backup", replica.name)
    m.receive(dest)
    t.disk.delete(t.row.name)
    with cut_commit(after=True), pytest.raises(OperationalError, match="reply"):
        ops.repair(*t.key, replica.pk, apply=True)
    connection.close()
    m.promote(dest, DATA)
    with pytest.raises(d.Conflict, match="healthy"):
        ops.repair(*t.key, replica.pk, apply=True)
    for ref in ("first", "second"):
        t.compare()
        assert not m.can_withdraw()
        with pytest.raises(d.Conflict):
            life.withdraw(*t.key, "staff", apply=True)
        assert life.release(*t.key, ref, "staff") == 1
        assert life.release(*t.key, ref, "staff") == 0
        m.holds.remove(ref)
    if m.can_withdraw():
        life.withdraw(*t.key, "staff", apply=True)
        m.withdrawn = True
    else:
        with pytest.raises(d.Conflict):
            life.withdraw(*t.key, "staff", apply=True)
    t.compare()
    assert storages["backup"].exists(replica.name)


def test_stale_checkpoint():
    t = published()
    step = moves.prepare(*t.key, "first", "backup")
    with cut_commit(), pytest.raises(OperationalError, match="commit"):
        moves.advance("a", step.pk)
    connection.close()
    step.refresh_from_db()
    assert step.state == "copied"
    disk = storages["backup"]
    name = step.copied.name
    disk.delete(name)
    disk.save(name, ContentFile(b"bad"))
    for inspect in (True, False):
        with pytest.raises(d.Unverified):
            moves.advance("a", step.pk, inspect=inspect)
        t.compare()
    assert moves.advance("a", step.pk, rollback=True) == "reverted"
    fresh = moves.prepare(*t.key, "second", "backup")
    assert moves.advance("a", fresh.pk) == "moved"
    assert d.read_bytes("a", "k", 1) == DATA
    assert disk.exists(name)
