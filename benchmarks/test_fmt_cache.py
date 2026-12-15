import concurrent.futures
import gzip
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    from .profiling.fmt_cache import materialize
except ImportError:
    from profiling.fmt_cache import materialize


class FormatCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "source.fmt"
        self.cache = self.root / "private"
        self.src.write_bytes(gzip.compress(b"original format", mtime=0))

    def prepare(self):
        return materialize(self.src, self.cache)

    def test_hit_and_stale_source(self):
        first = self.prepare()
        inode = first.stat().st_ino
        self.assertEqual(self.prepare().stat().st_ino, inode)
        timestamp = self.src.stat().st_mtime_ns
        self.src.write_bytes(gzip.compress(b"modified format", mtime=0))
        os.utime(self.src, ns=(timestamp, timestamp))
        second = self.prepare()
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), b"original format")
        self.assertEqual(second.read_bytes(), b"modified format")

    def test_corrupt_source_never_publishes_partial_format(self):
        first = self.prepare()
        self.src.write_bytes(self.src.read_bytes()[:-2])
        with self.assertRaises((EOFError, OSError)):
            self.prepare()
        self.assertEqual([p for p in self.cache.rglob("*") if p.is_file()], [first])
        self.src.write_bytes(b"not gzip")
        with self.assertRaises(ValueError):
            self.prepare()

    def test_repair_damaged_entry_and_concurrent_publish(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            paths = list(pool.map(lambda _: self.prepare(), range(8)))
        self.assertEqual(len(set(paths)), 1)
        path = paths[0]
        path.chmod(0o600)
        path.write_bytes(b"broken format!!")
        self.assertEqual(self.prepare().read_bytes(), b"original format")
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_wrong_entry_with_valid_plain_checksum_is_ignored(self):
        first = self.prepare()
        self.src.write_bytes(gzip.compress(b"second", mtime=0))
        second = self.prepare()
        second.unlink()
        (second.parent / first.name).write_bytes(first.read_bytes())
        self.assertEqual(self.prepare().read_bytes(), b"second")

    def test_failed_publication_cleans_temporary_file(self):
        with patch("os.replace", side_effect=PermissionError("read only")):
            with self.assertRaises(PermissionError):
                self.prepare()
        self.assertFalse(any(p.is_file() for p in self.cache.rglob("*")))
        self.assertEqual(self.prepare().read_bytes(), b"original format")

    def test_refuses_redirected_entry(self):
        first = self.prepare()
        entry = first.parent
        moved = self.root / "old"
        entry.rename(moved)
        entry.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.prepare()
