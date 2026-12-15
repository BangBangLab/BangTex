"""Measure font-name discovery and failed TFM search separately on Linux."""

import argparse
from pathlib import Path
import re
import subprocess
import tempfile
import time

from common import bench, execution, load_json, require_new_output, write_json_atomic


def run(case, exe, fmt, reference):
    samples = []
    with tempfile.TemporaryDirectory(prefix="bangtex-fontfind-") as tmp:
        job = Path(tmp)
        inputs = bench.prepare(case, job)
        if inputs != reference["inputs_sha256"]:
            raise ValueError(f"{case['id']}: recipe changed")
        env = execution.clean_env({"XETEX_CACHE_FAILED_TFM": "1"}, fixed=True)
        for _ in range(case["passes"]):
            start = time.monotonic()
            p = subprocess.run(execution.xelatex_cmd(exe, case["main"], fmt),
                               cwd=job, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=240, check=True)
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
    require_new_output(args.output, parser, "choose a new output path")
    baseline = load_json(args.reference)
    if baseline["mode"] != "pdf" or baseline["errors"]:
        parser.error("a successful PDF baseline is required")
    exe, fmt = Path(bench.executable(args.engine)), args.format.resolve(strict=True)
    report = {"engine_sha256": bench.digest(exe), "format_sha256": bench.digest(fmt),
              "reference_sha256": bench.digest(args.reference),
              "XETEX_CACHE_FAILED_TFM": "1", "cases": {}}
    for key in ("startup-page", "font-metrics", "persian-dropcap", "homework-cn"):
        result = run(bench.catalog()[key], exe, fmt, baseline["cases"][key])
        print(key, result["samples"], flush=True)
        report["cases"][key] = result
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
