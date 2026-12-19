"""Supervisor resources and file invalidation without a TeX installation."""

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

try:
    from . import test_support
except ImportError:
    import test_support

test_support.ensure_paths()
from bangtex_preamble import is_auxiliary
from bangtex_process import start_ready_process
from bangtex_watch import InotifyWatcher
from bangtex_zygote_protocol import receive_json, send_json


class SupervisorMessages(unittest.TestCase):
    def test_one_message_per_connection_and_size_limit(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b'{"cmd":')
            left.sendall(b'"ping"}\nunused')
            self.assertEqual(receive_json(right), {"cmd": "ping"})
            send_json(right, {"long": "x" * 80})
            with self.assertRaisesRegex(ValueError, "too large"):
                receive_json(left, limit=32)

    def test_eof_is_not_a_successful_reply(self):
        left, right = socket.socketpair()
        left.close()
        with right, self.assertRaises(EOFError):
            receive_json(right)


@unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux process and inotify APIs")
class SupervisorResources(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_failed_exec_closes_both_pipe_ends(self):
        fds = os.pipe()
        with patch("bangtex_process.os.pipe", return_value=fds), \
                patch("bangtex_process.subprocess.Popen", side_effect=FileNotFoundError), \
                self.assertRaises(FileNotFoundError):
            start_ready_process(["missing"], "--ready-fd", name="test", timeout=1)
        for fd in fds:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_startup_timeout_reaps_child_and_preserves_diagnostics(self):
        popen = subprocess.Popen
        children = []

        def start(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            return children[-1]

        for script, expected, timeout in (
            ("import time; time.sleep(20)", "no READY message", 0.1),
            ("raise SystemExit('startup diagnostic')", "startup diagnostic", 5),
        ):
            with self.subTest(script=script), patch("bangtex_process.subprocess.Popen", start), \
                    self.assertRaisesRegex(RuntimeError, expected):
                start_ready_process([sys.executable, "-c", script], "--ready-fd",
                                    name="test", timeout=timeout)
            self.assertIsNotNone(children[-1].returncode)

    def test_shared_watches_filter_auxiliary_files_and_follow_aliases(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        sub = self.root / "package"
        sub.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(sub, target_is_directory=True)
        header = sub / "pre.tex"
        header.touch()
        self.assertTrue(watcher.watch_file(alias / header.name, "header"))
        self.assertTrue(watcher.watch_inputs("search", [], [(self.root, True)], []))

        (sub / "main.aux").touch()
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), set())
        header.write_text("changed")
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"header"})
        (sub / "shadow.sty").touch()
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"search"})

        watcher.remove_owner("header")
        watcher.remove_owner("search")
        self.assertTrue(watcher.watch_file(alias / header.name, "new"))
        header.write_text("changed again")
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"new"})

    def test_incomplete_watch_set_is_discarded(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        path = self.root / "pre.tex"
        self.assertTrue(watcher.watch_file(path, "existing"))
        self.assertFalse(watcher.watch_inputs("new", [path, self.root / "missing" / "file"], [], []))
        path.touch()
        self.assertEqual(watcher.drain_invalidated(), {"existing"})

    def test_linked_input_tracks_target_edits_and_link_replacement(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        target = self.root / "available" / "font.conf"
        target.parent.mkdir()
        target.touch()
        link = self.root / "enabled.conf"
        link.symlink_to(target)
        self.assertTrue(watcher.watch_inputs("fonts", [link]))
        target.write_text("changed")
        self.assertEqual(watcher.drain_invalidated(), {"fonts"})
        link.unlink()
        self.assertEqual(watcher.drain_invalidated(), {"fonts"})

    def test_missing_search_root_invalidates_when_its_parent_appears(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        root = self.root / "new" / "packages"
        self.assertTrue(watcher.watch_inputs("search", [], [(root, True)]))
        (self.root / "unrelated").mkdir()
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), set())
        root.mkdir(parents=True)
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"search"})

    def test_recursive_search_follows_directory_aliases_once(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        search = self.root / "search"
        nested = self.root / "external" / "nested"
        search.mkdir()
        nested.mkdir(parents=True)
        (search / "link").symlink_to(nested.parent, target_is_directory=True)
        (nested / "back").symlink_to(search, target_is_directory=True)
        self.assertTrue(watcher.watch_inputs("search", [], [(search, True)]))
        (nested / "shadow.sty").touch()
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"search"})
        (nested / "package.aux").mkdir()
        self.assertEqual(watcher.drain_invalidated(is_auxiliary), {"search"})

    def test_unreadable_subtree_rolls_back_the_search(self):
        watcher = InotifyWatcher()
        self.addCleanup(watcher.close)
        with patch("bangtex_watch.os.scandir", side_effect=PermissionError):
            self.assertFalse(watcher.watch_inputs("search", [], [(self.root, True)]))
        (self.root / "package.sty").touch()
        self.assertEqual(watcher.drain_invalidated(), set())


if __name__ == "__main__":
    unittest.main()
