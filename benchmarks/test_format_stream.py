"""Run standalone stream fault tests with GNU ld and the host zlib."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "source/texk/web2c/xetexdir"
WRAPPED = "dup fclose malloc gzdopen gzbuffer gzsetparams gzclose gzread gzwrite".split()


@unittest.skipUnless(sys.platform == "linux" and shutil.which("cc"), "requires Linux C toolchain")
class FormatStream(unittest.TestCase):
    def test_faults(self):
        with tempfile.TemporaryDirectory() as job:
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-I", SOURCE,
                            SOURCE / "bangtex-format.c", ROOT / "benchmarks/format-stream-test.c",
                            *["-Wl,--wrap=" + name for name in WRAPPED],
                            "-lz", "-o", "test"], cwd=job, check=True)
            subprocess.run(["./test"], cwd=job, check=True, timeout=10)
