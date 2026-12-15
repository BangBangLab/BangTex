"""Exercise the optional failed-mktextfm cache on a candidate XeTeX binary."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

try:
    from . import test_support
except ImportError:
    import test_support


@unittest.skipUnless(os.environ.get("XETEX_TFM_TEST_ENGINE"),
                     "set XETEX_TFM_TEST_ENGINE to the candidate XeTeX binary")
class FailedTFMCache(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.engine = test_support.resolve_engine("XETEX_TFM_TEST_ENGINE", required=True)
        tfm = subprocess.check_output(["kpsewhich", "cmr10.tfm"], text=True).strip()
        shutil.copyfile(tfm, self.work / "seed.tfm")
        helper = self.work / "mktextfm"
        helper.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$1" >> calls
case "$1" in
  publish)
    cp seed.tfm late.tfm
    cp seed.tfm publish.tfm
    printf '%s\\n' "$PWD/publish.tfm";;
  *) exit 1;;
esac
""", encoding="ascii")
        helper.chmod(0o755)

    def trial(self, names, option="1", disabled=False, probe_option=None):
        calls = self.work / "calls"
        calls.write_text("", encoding="ascii")
        lines = [r"\catcode123=1 \catcode125=2", r"\suppressfontnotfounderror=1"]
        for name in names:
            if isinstance(name, tuple):
                name, quiet = name
                lines.append(r"\suppressfontnotfounderror=" + str(quiet))
            lines.append(r"\font\probe=" + name + r"\relax")
            lines.append(r"\immediate\write16{CHECK:" + name + r":\fontname\probe}")
        lines.append(r"\end")
        overrides = {"PATH": f"{self.work}:{os.environ['PATH']}", "TFMFONTS": "."}
        clear = []
        if option is None:
            clear.append("XETEX_CACHE_FAILED_TFM")
        else:
            overrides["XETEX_CACHE_FAILED_TFM"] = option
        if probe_option is None:
            clear.append("BANGTEX_PROBE_INSTALLED_TFM_ONLY")
        else:
            overrides["BANGTEX_PROBE_INSTALLED_TFM_ONLY"] = probe_option
        proc = test_support.run_ini_probe(
            self.engine, self.work, "\n".join(lines),
            extra_flags=("-no-mktex=tfm" if disabled else "-mktex=tfm",),
            env_overrides=overrides, clear_env=clear,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return calls.read_text().splitlines(), proc.stdout

    def test_default_and_invalid_values_do_not_cache(self):
        for option in (None, "0", "yes"):
            with self.subTest(option=option):
                self.assertEqual(self.trial(["absent"] * 2, option)[0], ["absent"] * 2)

    def test_deduplication_is_per_name_and_per_job(self):
        for _ in range(2):
            self.assertEqual(self.trial(["first", "second", "first", "second"])[0],
                             ["first", "second"])

    def test_later_tfm_is_visible_and_successful_helper_is_used(self):
        calls, log = self.trial(["late", "publish", "late"])
        self.assertEqual(calls, ["late", "publish"])
        self.assertIn("CHECK:late:nullfont", log)
        self.assertIn("CHECK:publish:publish", log)
        self.assertIn("CHECK:late:late", log)

    def test_disabled_generator_stays_disabled(self):
        self.assertEqual(self.trial(["absent", "absent"], disabled=True)[0], [])

    def test_fifo_eviction(self):
        names = [f"absent-{n}" for n in range(129)]
        self.assertEqual(self.trial(names + [names[1], names[0]])[0], names + [names[0]])

    def test_only_positive_suppression_skips_generation(self):
        calls, log = self.trial([("absent", -1), ("publish", 1), ("seed", 1),
                                 ("publish", 0), ("late", 1)], option=None, probe_option="1")
        self.assertEqual(calls, ["absent", "publish"])
        self.assertIn("CHECK:publish:nullfont", log)
        self.assertIn("CHECK:seed:seed", log)
        self.assertIn("CHECK:publish:publish", log)
        self.assertIn("CHECK:late:late", log)

    def test_probe_setting_is_explicit(self):
        for value in (None, "0", "yes"):
            with self.subTest(value=value):
                calls, _ = self.trial([("absent", 1)], option=None, probe_option=value)
                self.assertEqual(calls, ["absent"])


if __name__ == "__main__":
    unittest.main()
