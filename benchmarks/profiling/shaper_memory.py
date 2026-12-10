"""Measure peak engine RSS and targeted strdup leaks, separately from PDF timing."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


SOURCE = Path(__file__).with_suffix(".tex").resolve()


def run(binary, fmt, count, *, lsan=None):
    with tempfile.TemporaryDirectory(prefix="xetex-shaper-memory-") as tmp:
        job = Path(tmp)
        cmd = [str(binary), "-progname=xelatex", f"-fmt={fmt}", "-no-pdf",
               "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode", "-jobname=probe",
               r"\def\StressCount{" + str(count) + r"}\input{" + str(SOURCE) + "}"]
        env = {**os.environ, **bench.FIXED_ENV}
        if lsan:
            env.update(LD_PRELOAD=str(lsan), LSAN_OPTIONS="exitcode=0:fast_unwind_on_malloc=0")
        else:
            cmd = ["/usr/bin/time", "-f", "%M", "-o", "peak-kib", *cmd]
        proc = subprocess.run(cmd, cwd=job, env=env, text=True, errors="replace",
                              capture_output=True, timeout=300)
        if proc.returncode:
            raise RuntimeError((proc.stdout + proc.stderr)[-2000:])
        if lsan:
            if "SUMMARY: LeakSanitizer:" not in proc.stderr:
                raise RuntimeError("no successful full-process LSan report: " + proc.stderr[-1500:])
            blocks = re.split(r"\n\s*\n", proc.stderr)
            losses = [(int(b), int(n)) for block in blocks
                      if "strdup" in block and "layoutChars" in block
                      for b, n in re.findall(r"Direct leak of (\d+) byte\(s\) in (\d+) object", block)]
            return {"direct_bytes": sum(b for b, _ in losses),
                    "direct_allocations": sum(n for _, n in losses)}
        peak = int((job / "peak-kib").read_text())
        subprocess.run(["xdvipdfmx", "-q", "-E", "-o", "probe.pdf", "probe.xdv"],
                       check=True, cwd=job, env=env, timeout=60)
        sig = bench.fingerprint(job / "probe.pdf", {"expect_pages": 1,
                                                     "expect_text": ["Shaping probe complete."]})
        return peak, hashlib.sha256(json.dumps(sig, sort_keys=True).encode()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--count", type=int, default=150000)
    p.add_argument("--lsan", type=Path, help="optional GCC liblsan.so (debug symbols required)")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.count < 1 or args.output.exists():
        p.error("use a positive count and a new report path")
    fmt = args.format.resolve(strict=True)
    engines = {k: getattr(args, k).resolve(strict=True) for k in ("before", "after")}
    report = {"source_sha256": bench.digest(SOURCE), "format_sha256": bench.digest(fmt),
              "engine_sha256": {k: bench.digest(v) for k, v in engines.items()},
              "count": args.count, "peak_rss_kib": {k: [] for k in engines}}
    oracle = None
    for label in ("before", "after", "after", "before"):
        peak, sig = run(engines[label], fmt, args.count)
        if oracle is not None and sig != oracle:
            raise ValueError("PDF / sidecar oracle mismatch")
        oracle = sig
        report["peak_rss_kib"][label].append(peak)
        print(f"{label}: {peak} KiB", flush=True)
    report["median_rss_kib"] = {k: statistics.median(v) for k, v in report["peak_rss_kib"].items()}
    report["oracle_sha256"] = oracle
    if args.lsan:
        lib = args.lsan.resolve(strict=True)
        report["lsan"] = {"count": 256, "library_sha256": bench.digest(lib),
                          **{k: run(v, fmt, 256, lsan=lib) for k, v in engines.items()}}
        if not report["lsan"]["before"]["direct_allocations"]:
            raise ValueError("reference showed no targeted leak; check symbols and reference version")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")
    if args.lsan and report["lsan"]["after"]["direct_allocations"]:
        sys.exit("candidate still leaks from layoutChars -> strdup")


if __name__ == "__main__":
    main()
