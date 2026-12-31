"""Successor checks for the frozen phase 1 double."""

import sys
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from storeroom.versions import S3

from .scoped import ScopedMemory


class Isolation(unittest.TestCase):
    def test_scoped_lock(self):
        self.enterContext(
            patch.dict(sys.modules, {"storages.utils": SimpleNamespace(clean_name=str)})
        )
        disk = ScopedMemory()
        provider = S3(disk)
        until = datetime(2099, 1, 1, tzinfo=UTC)
        disk.lose_lock = True
        with self.assertRaises(TimeoutError):
            provider.protect("a", "1", until)
        self.assertEqual(provider.retention("a", "1"), until)
        self.assertIsNone(provider.retention("a", "2"))
        self.assertIsNone(provider.retention("b", "1"))
        provider.protect("b", "1", until + timedelta(days=1))
        self.assertEqual(provider.retention("a", "1"), until)
        disk.bucket_name = "different"
        self.assertIsNone(provider.retention("a", "1"))
