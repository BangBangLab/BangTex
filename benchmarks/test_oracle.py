"""Exercise the oracle against actual XeLaTeX PDFs and TeX sidecars."""

import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from .oracle import OracleError, _pixels, fingerprint
else:
    from oracle import OracleError, _pixels, fingerprint


class RGBFrames(unittest.TestCase):
    def test_truncated_frame_is_not_a_valid_page(self):
        with self.assertRaisesRegex(OracleError, "truncated"):
            _pixels(io.BytesIO(b"P6\n1 1\n255\n\xff\xff"), [{}])


@unittest.skipUnless(all(shutil.which(x) for x in
                         ["xelatex", "pdfinfo", "pdftotext", "pdftoppm"]),
                     "XeLaTeX and Poppler are required")
class PDFOracle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def compile(self, title="First", rule=8):
        source = (r"\documentclass{article}\pagestyle{empty}\begin{document}"
                  r"\special{pdf:docinfo << /Title (" + title + r") >>}"
                  r"Stable marker\newpage\rule{" + str(rule) + r"pt}{8pt}\end{document}")
        (self.work / "test.tex").write_text(source, encoding="ascii")
        proc = subprocess.run(["xelatex", "-no-shell-escape", "-halt-on-error",
                               "-interaction=nonstopmode", "test.tex"],
                              cwd=self.work, capture_output=True, check=False)
        self.assertEqual(0, proc.returncode, proc.stdout.decode(errors="replace"))
        return self.work / "test.pdf"

    def test_metadata_is_ignored_and_visual_change_is_local(self):
        case = {"expect_pages": 2, "expect_text": ["Stable marker"],
                "expect_files": {"test.aux": [r"\relax"]}}
        pdf = self.compile()
        original = pdf.read_bytes()
        baseline = fingerprint(pdf, case)
        self.compile(title="Second")
        self.assertNotEqual(original, pdf.read_bytes())
        self.assertEqual(baseline, fingerprint(pdf, case))
        self.compile(rule=20)
        changed = fingerprint(pdf, case)["page_fingerprints"]
        first, second = baseline["page_fingerprints"]
        self.assertEqual(first, changed[0])
        self.assertEqual(second["text_sha256"], changed[1]["text_sha256"])
        self.assertNotEqual(second["pixel_sha256"], changed[1]["pixel_sha256"])

    def test_assertions_and_sidecar_changes(self):
        pdf = self.compile()
        baseline = fingerprint(pdf, {})
        for spec in ({"expect_pages": 1}, {"expect_text": ["Absent"]},
                     {"expect_files": {"test.aux": ["Absent"]}},
                     {"expect_files": {"missing.toc": []}}):
            with self.subTest(spec=spec), self.assertRaises(OracleError):
                fingerprint(pdf, spec)
        with (self.work / "test.aux").open("a") as handle:
            handle.write("aux change\n")
        updated = fingerprint(pdf, {})
        self.assertNotEqual(baseline["sidecars"], updated["sidecars"])
        self.assertEqual(baseline["page_fingerprints"], updated["page_fingerprints"])


if __name__ == "__main__":
    unittest.main()
