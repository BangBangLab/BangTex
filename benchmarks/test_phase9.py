"""Unit tests for Phase 9 tooling (preview PDF compression and LLVM PGO+BOLT)."""

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SRC = Path(__file__).resolve().parent / "profiling"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    import llvm_pgo_bolt
    import phase9_pdf_zip


class Phase9PdfZipTests(unittest.TestCase):
    def test_driver_args_default_vs_explicit(self):
        self.assertEqual(phase9_pdf_zip.driver_args(9), [])
        self.assertEqual(
            phase9_pdf_zip.driver_args(1),
            ["-output-driver=xdvipdfmx -q -E -z 1"],
        )
        self.assertEqual(
            phase9_pdf_zip.driver_args(0),
            ["-output-driver=xdvipdfmx -q -E -z 0"],
        )


class LlvmPgoBoltTests(unittest.TestCase):
    def test_train_and_holdout_are_disjoint(self):
        self.assertFalse(set(llvm_pgo_bolt.TRAIN) & set(llvm_pgo_bolt.HOLDOUT))

    def test_wrapper_script_is_executable_and_preserves_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrap = Path(tmp) / "cc-wrap.sh"
            llvm_pgo_bolt.write_wrapper(
                wrap, "/usr/bin/clang-18",
                ["-march=x86-64-v3", "-flto=thin"],
                ["-fuse-ld=/usr/bin/ld.lld-18", "-Wl,--emit-relocs"],
            )
            self.assertTrue(os.access(wrap, os.X_OK))
            text = wrap.read_text(encoding="ascii")
            self.assertIn("-march=x86-64-v3 -flto=thin", text)
            self.assertIn("-fuse-ld=/usr/bin/ld.lld-18 -Wl,--emit-relocs", text)
            self.assertIn("*conftest*", text)
            self.assertIn("*ztest*", text)


if __name__ == "__main__":
    unittest.main()
