from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from storeroom.core import Conflict, Unverified
from storeroom.core.bundles import Draft, Snapshot
from storeroom.core.content import ContentId
from storeroom.core.lineage import Collection, Pin, Run

BUNDLE = b'[1,"field",[["rain",2,"6b51d431df5d7f141cbececcf79edf3dd861c3b4069f0b11661a3eefacbba918",null,null]]]'
RUN = (
    b'[1,"field","week",[101,"d7e06b7b2b9ca8f8b1223cb70d04e5e627462508d8f67a5428401a0c79416145"],'
    b'[3,"09f5ffef28309853265c4a98d0e56e1be522b6b402d8193594fd05103064fc6a"],[["python","3.12"]],0,[["unit","mm"]],[]]'
)


class LineageTests(TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.source = self.make("input", b"2 10")
        self.week = replace(self.make("week", b"12"), parents=(self.source.pin,))
        self.records = {
            r.name: (r.encode(), self.path / r.name) for r in (self.source, self.week)
        }
        self.collection = Collection("field", self.records)

    def make(self, name: str, data: bytes) -> Run:
        draft = Draft.create(self.path / name, "field")
        draft.stage("rain", BytesIO(data))
        return Run(
            "field",
            name,
            draft.publish().manifest.receipt,
            ContentId.from_bytes(b"sum"),
            (("python", "3.12"),),
            0,
            (("unit", "mm"),),
        )

    def test_canonical(self) -> None:
        pairs = (("z", "0"), ("a", "1"))
        a = replace(self.week, dependencies=pairs, config=pairs)
        b = replace(a, dependencies=pairs[::-1], config=pairs[::-1])
        self.assertEqual(a.pin, b.pin)
        self.assertEqual(Run.decode(a.encode()), b)

    def test_reject_alternate_encodings(self) -> None:
        for raw in (
            RUN + b" ",
            RUN.replace(b"[1,", b"[2,", 1),
            RUN.replace(b",0,", b",false,"),
            b"[]",
            b"[" * 2000,
            b"x" * 1048577,
        ):
            with self.assertRaises(ValueError):
                Run.decode(raw)

    def test_diamond(self) -> None:
        other = replace(self.week, name="other")
        end = replace(self.week, name="end", parents=(self.week.pin, other.pin))
        self.assertEqual(end.pin, replace(end, parents=end.parents[::-1]).pin)
        for r in other, end:
            self.records[r.name] = (r.encode(), self.path / "week")
        runs = Collection("field", self.records).trace(end.pin)
        self.assertEqual(len(runs), 4)
        self.assertEqual((runs[0], runs[-1]), (self.source, end))

    def test_direct_and_duplicate(self) -> None:
        for parents in ((self.week.pin,), (self.source.pin,) * 2):
            with self.assertRaises(Conflict):
                replace(self.week, parents=parents)

    def test_cycle(self) -> None:
        self.records["input"] = (
            replace(self.source, parents=(self.week.pin,)).encode(),
            self.path / "input",
        )
        with self.assertRaises(Conflict):
            Collection("field", self.records).trace(self.week.pin)

    def test_code_and_versions(self) -> None:
        self.assertNotEqual(
            self.week.pin, replace(self.week, code=ContentId.from_bytes(b"mean")).pin
        )
        self.assertNotEqual(self.week.pin, replace(self.week, dependencies=()).pin)
        with self.assertRaises(ValueError):
            replace(self.week, dependencies=self.week.dependencies * 2)

    def test_settings(self) -> None:
        for seed in (-1, True, 2**64):
            with self.assertRaises(ValueError):
                replace(self.week, seed=seed)
        for config in (self.week.config * 2, (("", "1"),), (("unit", "m\nm"),)):
            with self.assertRaises(ValueError):
                replace(self.week, config=config)
        self.assertNotEqual(self.week.pin, replace(self.week, seed=None).pin)

    def test_substitution(self) -> None:
        with self.assertRaises(Unverified):
            self.collection.trace(Pin("week", self.source.pin.receipt))
        self.records["input"] = (
            replace(self.source, seed=1).encode(),
            self.path / "input",
        )
        with self.assertRaises(Unverified):
            Collection("field", self.records).trace(self.week.pin)

    def test_parent_damage(self) -> None:
        (self.path / "input" / ContentId.from_bytes(b"2 10").digest).write_bytes(
            b"2 11"
        )
        with self.assertRaises(Unverified):
            self.collection.trace(self.week.pin)

    def test_sealed(self) -> None:
        allowed = {"week": self.records["week"]}
        view = Collection("field", allowed)
        allowed.update(self.records)
        with patch.object(Snapshot, "open") as opened:
            for collection in (
                view,
                Collection("other", allowed),
                Collection("field", {}),
            ):
                with self.assertRaisesRegex(LookupError, "^Run unavailable$"):
                    collection.trace(self.week.pin)
            opened.assert_not_called()

    def test_cross_tenant_parent(self) -> None:
        foreign = replace(self.source, tenant="other")
        child = replace(self.week, parents=(foreign.pin,))
        with self.assertRaises(LookupError):
            Collection(
                "field",
                {r.name: (r.encode(), self.path / r.name) for r in (foreign, child)},
            ).trace(child.pin)

    def test_replay(self) -> None:
        fresh = replace(
            self.make("fresh", b"12"), name="week", parents=self.week.parents
        )
        self.collection.check_replay(self.week.pin, fresh, self.path / "fresh")
        for changed in (
            replace(fresh, seed=2),
            replace(fresh, config=()),
            replace(fresh, parents=()),
            replace(fresh, dependencies=()),
            replace(fresh, code=self.source.bundle),
        ):
            with self.assertRaises(Unverified):
                self.collection.check_replay(
                    self.week.pin, changed, self.path / "fresh"
                )
        with self.assertRaises(Conflict):
            self.collection.check_replay(self.week.pin, fresh, self.path / "week")
        with self.assertRaises(Unverified):
            self.collection.check_replay(self.week.pin, fresh, self.path / "input")

    def test_v1(self) -> None:
        old = Run.decode(RUN)
        self.assertEqual(old, replace(self.week, parents=()))
        self.assertEqual(
            old.pin.receipt,
            ContentId(
                203, "6c7124e059c87281e5c648838765749b39b4311e1107b8dbe05c40ec9911615a"
            ),
        )
        path = self.path / "import"
        Snapshot.from_export(path, "field", old.bundle, BytesIO(BUNDLE + b"12"))
        self.assertEqual(
            Collection("field", {"week": (RUN, path)}).trace(old.pin), (old,)
        )
