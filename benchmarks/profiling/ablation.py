"""Paired PDF-mode diagnostics for automatic TFM generation or .fmt storage."""

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import statistics
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


def trial(case, engine, fmt, reference, flags, timeout):
    with tempfile.TemporaryDirectory(prefix="xetex-ablation-") as tmp:
        job = Path(tmp)
        if bench.prepare(case, job) != reference["inputs_sha256"]:
            raise ValueError("source or recipe differs from the reference")
        argv = [engine, "-progname=xelatex", f"-fmt={fmt}", "-interaction=nonstopmode",
                "-file-line-error", "-halt-on-error", "-no-shell-escape"]
        argv.extend(flags)
        samples = [bench.timed([*argv, case["main"]], job, timeout) for _ in range(case["passes"])]
        pdf = (job / case["main"]).with_suffix(".pdf")
        report = bench.fingerprint(pdf, case)
        if report != reference["oracle"]:
            raise ValueError("output differs: " + "; ".join(bench.differences(reference["oracle"], report)))
        log = job / "missfont.log"
        attempts = Counter(log.read_text().splitlines()) if log.exists() else {}
    return {"wall_s": sum(samples), "pass_wall_s": samples, "missfont_log": attempts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("factor", choices=["missing-tfm", "format-storage"])
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or min(args.repeats, args.timeout) < 1:
        parser.error("new output path and positive repeats/timeout required")
    base = json.loads(args.baseline.read_text())
    engine, fmt = bench.executable(args.engine), args.format.resolve(strict=True)
    case = bench.catalog()["homework-cn" if args.factor == "missing-tfm" else "shipout-order"]
    ref = base["cases"][case["id"]]
    if base["mode"] != "pdf" or base["errors"]:
        raise ValueError("a successful PDF-mode baseline is required")
    env = bench.environment(engine, fmt, {case["id"]: case})
    for key in ("engine_sha256", "format_sha256", "font_inventory_sha256", "cpu", "fixed_env"):
        if base["environment"][key] != env[key]:
            raise ValueError(f"different environment: {key}")
    if any(base["environment"]["tools"].get(k) != v for k, v in env["tools"].items()):
        raise ValueError("different tool versions")
    changed = "no_mktex_tfm" if args.factor == "missing-tfm" else "uncompressed_fmt"
    report = {"case": case["id"], "factor": args.factor, "inputs_sha256": ref["inputs_sha256"],
              "baseline_sha256": bench.digest(args.baseline), "baseline_median_s": ref["median_s"],
              "conditions": {"default": [], changed: []}, "oracle_matched": True}
    with tempfile.TemporaryDirectory(prefix="xetex-format-") as tmp:
        other_fmt, flags = fmt, ["-no-mktex=tfm"]
        if args.factor == "format-storage":
            other_fmt, flags = Path(tmp) / fmt.name, []
            with gzip.open(fmt, "rb") as src, other_fmt.open("xb") as out:
                shutil.copyfileobj(src, out)
            report["format_bytes"] = {"gzip": fmt.stat().st_size, "plain": other_fmt.stat().st_size}
            report["plain_format_sha256"] = bench.digest(other_fmt)
        for rep in range(args.repeats):
            for alt in ((False, True) if rep % 2 == 0 else (True, False)):
                label = changed if alt else "default"
                result = trial(case, engine, other_fmt if alt else fmt, ref, flags if alt else [], args.timeout)
                report["conditions"][label].append(result)
                print(f"{label}: {result['wall_s']:.3f} s; {sum(result['missfont_log'].values())} missfont.log lines", flush=True)
    report["medians_s"] = {k: statistics.median(x["wall_s"] for x in v)
                           for k, v in report["conditions"].items()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
