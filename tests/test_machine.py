from hashlib import sha256
from importlib.util import find_spec
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TransactionTestCase

from storeroom import documents as d
from storeroom import lifecycle

from .test_documents import publish, reserve


class Reliability(TransactionTestCase):
    def test_lost_response(self):
        row = reserve()
        save = default_storage.save

        def ambiguous(*args):
            save(*args)
            raise TimeoutError

        with (
            patch.object(default_storage, "save", ambiguous),
            self.assertRaises(TimeoutError),
        ):
            d.write("shop", row.pk, ContentFile(b"signed"))
        with (
            patch.object(default_storage, "open", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            publish(row)
        self.assertEqual(publish(row), publish(row))

    @skipUnless(find_spec("hypothesis"), "optional state machine")
    def test_machine(self):
        from hypothesis import settings
        from hypothesis.stateful import (
            RuleBasedStateMachine,
            invariant,
            precondition,
            rule,
            run_state_machine_as_test,
        )

        case = self

        class Machine(RuleBasedStateMachine):
            def __init__(self):
                super().__init__()
                self.tenant = uuid4().hex
                self.row = d.reserve(
                    tenant=self.tenant,
                    key="one",
                    request="r",
                    digest=sha256(b"x").hexdigest(),
                    size=1,
                    expected=0,
                )
                self.ref = None
                self.visible = True
                d.write(self.tenant, self.row.pk, ContentFile(b"x"))
                self.rev = d.finalize(
                    self.tenant, self.row.pk, authorize=lambda *_: True
                )

            @rule()
            def replay(self):
                if self.visible:
                    case.assertEqual(
                        self.rev,
                        d.finalize(self.tenant, self.row.pk, authorize=lambda *_: True),
                    )
                else:
                    with case.assertRaises(d.Conflict):
                        d.finalize(self.tenant, self.row.pk, authorize=lambda *_: True)

            @precondition(lambda self: self.visible)
            @rule()
            def toggle(self):
                if self.ref:
                    lifecycle.release(self.tenant, self.row.pk, self.ref, "actor")
                    self.ref = None
                else:
                    self.ref = uuid4().hex
                    lifecycle.hold(self.tenant, self.row.pk, self.ref, "actor")

            @precondition(lambda self: self.visible)
            @rule()
            def withdraw(self):
                if self.ref:
                    with case.assertRaises(d.Conflict):
                        lifecycle.withdraw(
                            self.tenant, self.row.pk, "actor", apply=True
                        )
                else:
                    lifecycle.withdraw(self.tenant, self.row.pk, "actor", apply=True)
                    self.visible = False

            @invariant()
            def readable(self):
                case.assertEqual(self.rev.document.history().exists(), self.visible)
                if self.visible:
                    case.assertEqual(d.read_bytes(self.tenant, "one", 1), b"x")

        run_state_machine_as_test(
            Machine,
            settings=settings(
                max_examples=10, stateful_step_count=10, deadline=None, database=None
            ),
        )

    def test_leak_guard(self):
        from experiments.beta.endurance import check

        check(1, 1, 1, 0)
        for args in [(2, 1, 1, 0), (1, 1, 1, 1), (1, 1, 1 << 30, 0)]:
            with self.assertRaises(RuntimeError):
                check(*args)
