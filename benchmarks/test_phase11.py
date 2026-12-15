"""Phase 11 tests: engine preamble audit, contrib special restore, native C validator, and audited caching."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

try:
    from . import test_support
except ImportError:
    import test_support

test_support.ensure_paths()
import bench
import bangtex_preamble as pre
import bangtex_zygote as bz

ROOT = test_support.REPO_ROOT
CHECK_BIN = ROOT / "build" / "bangtex-preamble-check"
MULTIPASS = ROOT / "tools" / "bangtex-multipass"


@unittest.skipUnless(CHECK_BIN.is_file() and os.access(CHECK_BIN, os.X_OK),
                     "requires built build/bangtex-preamble-check")
class NativeValidatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_sha256_hash_files_matches_python_across_boundaries(self):
        files = []
        for size in (0, 1, 3, 55, 56, 63, 64, 65, 127, 128, 129, 131072):
            p = self.root / f"blob_{size}.bin"
            p.write_bytes(os.urandom(size))
            files.append(p)
        engine = ROOT / "build" / "bangtex"
        if engine.is_file():
            files.append(engine)
        got = pre.native_hash_files(CHECK_BIN, [str(p) for p in files])
        for p in files:
            expected = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(got[str(p)], expected, f"SHA-256 mismatch for {p}")

    @unittest.skipUnless(shutil.which("fc-list") and shutil.which("fc-conflist"),
                         "requires Fontconfig utilities")
    def test_font_state_matches_python_bit_for_bit_and_detects_changes(self):
        py_fonts, py_cfgs = pre.font_state(self.root)
        c_fonts, c_cfgs = pre.native_font_state(CHECK_BIN, self.root)
        self.assertEqual(c_fonts, py_fonts)
        self.assertEqual(c_cfgs, py_cfgs)

        # Live isolated Fontconfig same-mtime edit + new font appearance.
        fonts_dir = self.root / "fonts"
        fonts_dir.mkdir()
        source = subprocess.check_output(["fc-list", "--format=%{file}\n"]).decode().splitlines()
        font = next((Path(p) for p in source if p.lower().endswith((".ttf", ".otf")) and Path(p).is_file()), None)
        if font is None:
            return
        shutil.copyfile(font, fonts_dir / ("a" + font.suffix))
        cfg = self.root / "fonts.conf"
        cfg.write_text(f"<fontconfig><dir>{fonts_dir}</dir><cachedir>{self.root}/fc</cachedir><!-- 1 --></fontconfig>")
        with patch.dict(os.environ, FONTCONFIG_FILE=str(cfg)):
            f1, c1 = pre.native_font_state(CHECK_BIN, self.root)
            self.assertEqual((f1, c1), pre.font_state(self.root))
            stamp = cfg.stat().st_mtime_ns
            cfg.write_bytes(cfg.read_bytes().replace(b" 1 ", b" 2 "))
            os.utime(cfg, ns=(stamp, stamp))
            f2, c2 = pre.native_font_state(CHECK_BIN, self.root)
            self.assertEqual(f1, f2)
            self.assertNotEqual(c1, c2)
            shutil.copyfile(font, fonts_dir / ("b" + font.suffix))
            f3, _ = pre.native_font_state(CHECK_BIN, self.root)
            self.assertNotEqual(f2, f3)

    def test_dir_state_matches_python_with_symlinks_unicode_aux_and_cycles(self):
        sub = self.root / "sub"
        sub.mkdir()
        (self.root / "main.tex").write_text("x")
        (self.root / "main.aux").write_text("aux")
        (self.root / "main.run.xml").write_text("xml")
        (self.root / ".aux").write_text("dotfile not aux")
        (sub / "中文 文件.sty").write_text("utf8")
        os.symlink("main.tex", self.root / "ok_link.tex")
        os.symlink("missing_target", self.root / "dangling.tex")

        py_hex = pre.directory_state([(str(self.root), True)])
        payload = b"D\0" + b"1\0" + os.fsencode(str(self.root)) + b"\0E\0"
        c_hex = subprocess.check_output([str(CHECK_BIN), "dir-state"], input=payload).decode().strip()
        self.assertEqual(c_hex, py_hex)

        os.symlink(str(self.root), sub / "loop")
        proc = subprocess.run([str(CHECK_BIN), "dir-state"], input=payload, capture_output=True)
        self.assertNotEqual(proc.returncode, 0)

    def test_verify_cache_tamper_detection(self):
        eng = self.root / "engine"
        base = self.root / "base.fmt"
        snap = self.root / "snap.fmt"
        dep = self.root / "dep.sty"
        missing = self.root / "missing.sty"
        sdir = self.root / "search"
        sdir.mkdir()
        (sdir / "keep.tex").write_text("ok")
        for f, b in ((eng, b"engine-bytes"), (base, b"base-bytes"), (snap, b"snap-bytes"), (dep, b"dep-bytes")):
            f.write_bytes(b)
        fonts, cfgs = pre.native_font_state(CHECK_BIN, self.root)
        record = dict(
            format=pre.digest(snap),
            engine_hash=pre.digest(eng),
            base_hash=pre.digest(base),
            fonts=fonts,
            font_configs=[[p, h] for p, h in cfgs],
            inputs={str(dep): pre.digest(dep)},
            roots=[[str(sdir), False]],
            names=pre.directory_state([(str(sdir), False)]),
            missing=[str(missing)],
        )
        self.assertTrue(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))

        # 1. Same-mtime dependency mutation
        st = dep.stat().st_mtime_ns
        dep.write_bytes(b"DEP-BYTES")
        os.utime(dep, ns=(st, st))
        self.assertFalse(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))
        dep.write_bytes(b"dep-bytes")
        self.assertTrue(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))

        # 2. Symlinked snapshot forbidden
        snap_link = self.root / "snap_link.fmt"
        os.symlink(snap, snap_link)
        self.assertFalse(pre.native_verify_cache(CHECK_BIN, self.root, snap_link, eng, base, record))

        # 3. Missing file appears
        missing.write_text("now present")
        self.assertFalse(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))
        missing.unlink()

        # 4. New non-aux file in search root (miss-then-create shadowing)
        shadow = sdir / "shadow.sty"
        shadow.write_text("shadow")
        self.assertFalse(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))
        shadow.unlink()
        # Auxiliary file in search root MUST NOT invalidate
        (sdir / "temp.aux").write_text("aux")
        self.assertTrue(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))

        # 5. Tampered snapshot bytes
        snap.write_bytes(b"corrupt")
        self.assertFalse(pre.native_verify_cache(CHECK_BIN, self.root, snap, eng, base, record))


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE") and os.environ.get("XETEX_TEST_FORMAT"),
                     "set BANGTEX_TEST_ENGINE and XETEX_TEST_FORMAT")
class LiveAuditedPreambleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = str(test_support.resolve_engine(required=True))
        self.base = test_support.resolve_format()
        env = patch.dict(os.environ, bench.FIXED_ENV)
        env.start()
        self.addCleanup(env.stop)

    def _make_audited_project(self, subdir, pre_body, doc_body, *, extra_files=None):
        proj = self.root / subdir
        proj.mkdir(parents=True, exist_ok=True)
        (proj / "pre.tex").write_text(pre.GUARD + "\n" + pre_body + "\n", encoding="utf-8")
        doc = proj / "main.tex"
        doc.write_text("\\input{pre.tex}\n" + doc_body + "\n", encoding="utf-8")
        cfg = proj / "pre.json"
        cfg.write_text(json.dumps({"static": True, "preamble": "pre.tex", "audit": True}))
        for rel, content in (extra_files or {}).items():
            target = proj / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return proj, doc, cfg

    def test_contrib_special_and_deferred_write_byte_exact_xdv(self):
        pre_body = (
            "\\documentclass{article}\n"
            "\\usepackage{xcolor}\n"
            "\\color{red}\n"
            "\\makeatletter\\write\\@auxout{\\noexpand\\def\\noexpand\\btDeferredOk{1}}\\makeatother"
        )
        doc_body = "\\begin{document}\nHello audited specials!\n\\end{document}"
        proj, doc, cfg = self._make_audited_project("specials", pre_body, doc_body)
        cache = self.root / "cache_specials"
        fmt, hit = pre.materialize(self.engine, self.base, doc, cfg, cache)
        self.assertFalse(hit)
        fmt2, hit2 = pre.materialize(self.engine, self.base, doc, cfg, cache)
        self.assertTrue(hit2)
        self.assertEqual(fmt, fmt2)

        # Also test Python fallback against the exact same v3 cache entry.
        with patch.dict(os.environ, BANGTEX_PREAMBLE_CHECK="0"):
            fmt3, hit3 = pre.materialize(self.engine, self.base, doc, cfg, cache)
            self.assertTrue(hit3)
            self.assertEqual(fmt, fmt3)

        cold = self.root / "cold_specials"
        cold.mkdir()
        (cold / "main.tex").write_text(pre_body + "\n" + doc_body + "\n", encoding="utf-8")
        subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                        "-interaction=nonstopmode", f"-fmt={self.base}", "main.tex"],
                       cwd=cold, check=True, capture_output=True)
        subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                        "-interaction=nonstopmode", f"-fmt={fmt}", "main.tex"],
                       cwd=proj, check=True, capture_output=True)
        self.assertEqual((cold / "main.xdv").read_bytes(), (proj / "main.xdv").read_bytes())
        self.assertIn("btDeferredOk", (proj / "main.aux").read_text())
        self.assertEqual((cold / "main.aux").read_text(), (proj / "main.aux").read_text())

    def test_negative_audit_rejections(self):
        cases = [
            ("clock_year", "\\documentclass{article}\n\\edef\\leaked{\\the\\year}"),
            ("clock_time", "\\documentclass{article}\n\\edef\\leaked{\\the\\time}"),
            ("creationdate", "\\documentclass{article}\n\\edef\\leaked{\\creationdate}"),
            ("elapsedtime", "\\documentclass{article}\n\\edef\\leaked{\\the\\elapsedtime}"),
            ("uniformdeviate", "\\documentclass{article}\n\\edef\\leaked{\\uniformdeviate 10}"),
            ("setrandomseed", "\\documentclass{article}\n\\setrandomseed 42"),
            ("openout_write", "\\documentclass{article}\n\\newwrite\\btout\\immediate\\openout\\btout=leaked.txt\\immediate\\write\\btout{x}\\immediate\\closeout\\btout"),
            ("unsafe_box", "\\documentclass{article}\n\\hbox{leak}"),
            ("openin_aux", "\\documentclass{article}\n\\newread\\btin\\openin\\btin=main.aux\\closein\\btin"),
            ("tex_error", "\\documentclass{article}\n\\definitelyUndefinedControlSeq"),
            ("uncaptured_warning", "\\documentclass{article}\n\\immediate\\write16{Custom Warning: uncaptured}"),
        ]
        for label, pre_body in cases:
            with self.subTest(case=label):
                proj, doc, cfg = self._make_audited_project(
                    f"neg_{label}", pre_body, "\\begin{document}Hi\\end{document}",
                    extra_files={"main.aux": "% stale aux\n"} if label == "openin_aux" else None,
                )
                with self.assertRaises(ValueError, msg=f"expected rejection for {label}"):
                    pre.materialize(self.engine, self.base, doc, cfg, self.root / f"c_{label}")

    def test_pgf_random_seed_reseeded_across_dates_and_explicit_seed_preserved(self):
        # Default PGF seed must track runtime SOURCE_DATE_EPOCH across dates!
        pre_body = "\\documentclass{article}\n\\usepackage{pgfmath}"
        doc_body = (
            "\\begin{document}\n"
            "\\pgfmathparse{random(1,100000)}\\immediate\\write16{RND=\\pgfmathresult}\n"
            "\\end{document}"
        )
        proj, doc, cfg = self._make_audited_project("pgf_default", pre_body, doc_body)
        cache = self.root / "cache_pgf"
        with patch.dict(os.environ, SOURCE_DATE_EPOCH="1700000000", FORCE_SOURCE_DATE="1", TZ="UTC"):
            fmt, _ = pre.materialize(self.engine, self.base, doc, cfg, cache)
        # Run at a DIFFERENT date/minute!
        later = dict(os.environ, SOURCE_DATE_EPOCH="1735689660", FORCE_SOURCE_DATE="1", TZ="UTC")
        cold_dir = self.root / "cold_pgf"
        cold_dir.mkdir()
        (cold_dir / "main.tex").write_text(pre_body + "\n" + doc_body + "\n")
        p_cold = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                                 "-interaction=nonstopmode", f"-fmt={self.base}", "main.tex"],
                                cwd=cold_dir, env=later, check=True, capture_output=True, text=True)
        p_warm = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                                 "-interaction=nonstopmode", f"-fmt={fmt}", "main.tex"],
                                cwd=proj, env=later, check=True, capture_output=True, text=True)
        r_cold = [l for l in p_cold.stdout.splitlines() if l.startswith("RND=")][0]
        r_warm = [l for l in p_warm.stdout.splitlines() if l.startswith("RND=")][0]
        self.assertEqual(r_cold, r_warm)
        # Confirm it actually changed relative to dump timestamp!
        p_dump_ts = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                                    "-interaction=nonstopmode", f"-fmt={fmt}", "main.tex"],
                                   cwd=proj, env=dict(os.environ, SOURCE_DATE_EPOCH="1700000000",
                                                      FORCE_SOURCE_DATE="1", TZ="UTC"),
                                   check=True, capture_output=True, text=True)
        r_dump = [l for l in p_dump_ts.stdout.splitlines() if l.startswith("RND=")][0]
        self.assertNotEqual(r_warm, r_dump)

        # Explicit \pgfmathsetseed{42} must stay pinned across dates!
        pre_exp = "\\documentclass{article}\n\\usepackage{pgfmath}\n\\pgfmathsetseed{42}"
        proj2, doc2, cfg2 = self._make_audited_project("pgf_explicit", pre_exp, doc_body)
        fmt_exp, _ = pre.materialize(self.engine, self.base, doc2, cfg2, self.root / "cache_pgf2")
        p_exp1 = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                                 "-interaction=nonstopmode", f"-fmt={fmt_exp}", "main.tex"],
                                cwd=proj2, env=later, check=True, capture_output=True, text=True)
        cold2 = self.root / "cold_pgf2"
        cold2.mkdir()
        (cold2 / "main.tex").write_text(pre_exp + "\n" + doc_body + "\n")
        p_cold2 = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                                  "-interaction=nonstopmode", f"-fmt={self.base}", "main.tex"],
                                 cwd=cold2, env=later, check=True, capture_output=True, text=True)
        self.assertEqual(
            [l for l in p_exp1.stdout.splitlines() if l.startswith("RND=")][0],
            [l for l in p_cold2.stdout.splitlines() if l.startswith("RND=")][0],
        )

    def test_benign_warning_replay_latex2e_and_expl3(self):
        pre_body = (
            "\\documentclass{article}\n"
            "\\makeatletter\\PackageWarning{demo}{Hello \\string#1 and \\% warning}\\makeatother\n"
            "\\ExplSyntaxOn\\msg_new:nnn{demomod}{test}{Expl3~warning~text}\\msg_warning:nn{demomod}{test}\\ExplSyntaxOff"
        )
        doc_body = "\\begin{document}\nBody.\n\\end{document}"
        proj, doc, cfg = self._make_audited_project("warns", pre_body, doc_body)
        fmt, hit = pre.materialize(self.engine, self.base, doc, cfg, self.root / "cache_warns")
        self.assertFalse(hit)
        p = subprocess.run([self.engine, "-progname=xelatex", "-no-pdf", "-halt-on-error",
                            "-interaction=nonstopmode", f"-fmt={fmt}", "main.tex"],
                           cwd=proj, check=True, capture_output=True, text=True)
        log = (proj / "main.log").read_text(errors="replace")
        for needle in ("Package demo Warning: Hello #1 and \\% warning", "Package demomod Warning: Expl3 warning text"):
            self.assertIn(needle, p.stdout)
            self.assertIn(needle, log)

    def test_local_included_setup_auto_tracked_and_zygote_invalidated(self):
        proj, doc, cfg = self._make_audited_project(
            "local_inc",
            "\\documentclass{article}\n\\input{setup.tex}",
            "\\begin{document}\n\\myTag\n\\end{document}",
            extra_files={"setup.tex": "\\newcommand{\\myTag}{VERSION-ONE}\n"},
        )
        cache = self.root / "cache_inc"
        zdir = self.root / "zygote_inc"
        self.addCleanup(lambda: bz.stop_supervisor(zdir))

        cmd = [str(MULTIPASS), "--passes", "1", "--engine", self.engine,
               "--format", str(self.base), "--preamble-cache", str(cache),
               "--preamble-config", str(cfg), "--zygote", str(zdir), str(doc)]
        p1 = subprocess.run(cmd, check=True, capture_output=True, text=True)
        self.assertIn("preamble cache built", p1.stderr)
        self.assertIn("VERSION-ONE", subprocess.check_output(["pdftotext", str(proj / "main.pdf"), "-"]).decode())

        p2 = subprocess.run(cmd, check=True, capture_output=True, text=True)
        self.assertIn("preamble cache hit", p2.stderr)

        # Edit setup.tex (NOT listed in pre.json dependencies!) -> must invalidate BOTH Zygote & preamble cache!
        (proj / "setup.tex").write_text("\\newcommand{\\myTag}{VERSION-TWO}\n", encoding="utf-8")
        p3 = subprocess.run(cmd, check=True, capture_output=True, text=True)
        self.assertIn("preamble cache built", p3.stderr)
        self.assertIn("VERSION-TWO", subprocess.check_output(["pdftotext", str(proj / "main.pdf"), "-"]).decode())

    def test_real_world_audited_preambles_byte_exact_pdf(self):
        cat = bench.catalog("full")
        for cid in ("thu-dissertation", "exam-table", "bilingual-thesis", "section-bibliographies"):
            with self.subTest(case=cid):
                c = cat[cid]
                cold_dir = self.root / f"rw_cold_{cid}"
                warm_dir = self.root / f"rw_warm_{cid}"
                cache_dir = self.root / f"rw_cache_{cid}"
                bench.prepare(c, cold_dir)
                bench.prepare(c, warm_dir)
                main_tex = c["main"]
                extra_pre = c.get("preamble", "")
                src = (warm_dir / main_tex).read_text(encoding="utf-8")
                idx = src.find(r"\begin{document}")
                preamble = (extra_pre + "\n" if extra_pre else "") + src[:idx]
                (warm_dir / "bt_pre.tex").write_text(pre.GUARD + "\n" + preamble, encoding="utf-8")
                (warm_dir / main_tex).write_text("\\input{bt_pre.tex}\n" + src[idx:], encoding="utf-8")
                cfg = warm_dir / "bt_pre.json"
                cfg.write_text(json.dumps({"static": True, "preamble": "bt_pre.tex", "audit": True}))

                fmt, hit1 = pre.materialize(self.engine, self.base, warm_dir / main_tex, cfg, cache_dir)
                self.assertFalse(hit1)
                fmt2, hit2 = pre.materialize(self.engine, self.base, warm_dir / main_tex, cfg, cache_dir)
                self.assertTrue(hit2)
                self.assertEqual(fmt, fmt2)

                stem = Path(main_tex).stem
                for work, fpath, use_extra in ((cold_dir, self.base, extra_pre), (warm_dir, fmt, "")):
                    for pnum in range(1, c["passes"] + 1):
                        arg = (use_extra + f"\\input{{{main_tex}}}") if use_extra else main_tex
                        argv = [self.engine, "-progname=xelatex", "-interaction=nonstopmode",
                                "-file-line-error", "-halt-on-error", "-no-shell-escape",
                                f"-fmt={fpath}", f"-jobname={stem}"]
                        if pnum < c["passes"]:
                            argv.append("-no-pdf")
                        argv.append(arg)
                        subprocess.run(argv, cwd=work, check=True, capture_output=True)
                        for t in c.get("tools", []):
                            if t["after"] == pnum:
                                subprocess.run([t["name"], t.get("stem", stem)], cwd=work, check=True, capture_output=True)

                self.assertEqual(
                    (cold_dir / f"{stem}.pdf").read_bytes(),
                    (warm_dir / f"{stem}.pdf").read_bytes(),
                    f"PDF bytes differed for {cid}",
                )


if __name__ == "__main__":
    unittest.main()
