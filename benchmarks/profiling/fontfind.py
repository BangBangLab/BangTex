"""Measure font-name discovery and failed TFM search separately on Linux."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


def run(case, exe, fmt, reference):
    samples = []
    with tempfile.TemporaryDirectory(prefix="bangtex-fontfind-") as tmp:
        job = Path(tmp)
        inputs = bench.prepare(case, job)
        if inputs != reference["inputs_sha256"]:
            raise ValueError(f"{case['id']}: recipe changed")
        env = {**os.environ, **bench.FIXED_ENV, "XETEX_CACHE_FAILED_TFM": "1"}
        for _ in range(case["passes"]):
            start = time.monotonic()
            p = subprocess.run([exe, "-progname=xelatex", f"-fmt={fmt}", "-no-shell-escape",
                                "-halt-on-error", "-interaction=nonstopmode", case["main"]],
                               cwd=job, env=env, capture_output=True, timeout=240, check=True)
            elapsed = time.monotonic() - start
            data = re.findall(rb"^FONTFIND ([\d. ]+)$", p.stderr, re.M)
            if len(data) != 1:
                raise ValueError("missing/duplicate probe output")
            fields = iter(data[0].split())
            def counter():
                return {"calls": int(next(fields)), "elapsed_s": float(next(fields))}
            sample = {"wall_s": elapsed, "lookup": counter(), "fc_list": counter(),
                      "patterns": int(next(fields)), "ft_face_in_lookup": counter(),
                      "create_font_in_lookup": counter(), "tfm_generation_path": counter()}
            samples.append(sample)
        pdf = (job / case["main"]).with_suffix(".pdf")
        observed = bench.fingerprint(pdf, case)
        if observed != reference["oracle"]:
            raise ValueError(bench.differences(reference["oracle"], observed))
        log = job / "missfont.log"
        failures = log.read_text().splitlines() if log.is_file() else []
    return {"samples": samples, "inputs_sha256": inputs, "oracle_matched": True,
            "missfont_log_lines": len(failures)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--format", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose a new output path")
    baseline = json.loads(args.reference.read_text())
    if baseline["mode"] != "pdf" or baseline["errors"]:
        parser.error("a successful PDF baseline is required")
    exe, fmt = args.engine.resolve(), args.format.resolve()
    report = {"engine_sha256": bench.digest(exe), "format_sha256": bench.digest(fmt),
              "reference_sha256": bench.digest(args.reference),
              "XETEX_CACHE_FAILED_TFM": "1", "cases": {}}
    for key in ("startup-page", "font-metrics", "persian-dropcap", "homework-cn"):
        result = run(bench.catalog()[key], exe, fmt, baseline["cases"][key])
        print(key, result["samples"], flush=True)
        report["cases"][key] = result
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
