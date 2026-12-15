"""Paired PDF-mode diagnostics for automatic TFM generation or .fmt storage."""

import argparse
from collections import Counter
from pathlib import Path
import statistics
import tempfile

from common import (bench, execution, load_json, materialize, paired_trials,
                    require_new_output, validate_baseline, write_json_atomic)


def trial(case, engine, fmt, reference, flags, timeout):
    if case.get("tools") or "bibtex_after_pass" in case:
        raise ValueError("ablation.trial only supports XeLaTeX-only recipes")
    with tempfile.TemporaryDirectory(prefix="xetex-ablation-") as tmp:
        job = Path(tmp)
        if bench.prepare(case, job) != reference["inputs_sha256"]:
            raise ValueError("source or recipe differs from the reference")
        argv = execution.xelatex_cmd(engine, case["main"], fmt, extra=flags)
        samples = [bench.timed(argv, job, timeout) for _ in range(case["passes"])]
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
    require_new_output(args.output, parser)
    if min(args.repeats, args.timeout) < 1:
        parser.error("positive repeats/timeout required")
    base = load_json(args.baseline)
    engine, fmt = bench.executable(args.engine), args.format.resolve(strict=True)
    case = bench.catalog()["homework-cn" if args.factor == "missing-tfm" else "shipout-order"]
    ref = base["cases"][case["id"]]
    env = bench.environment(engine, fmt, {case["id"]: case})
    validate_baseline(base, env,
                      fields=("engine_sha256", "format_sha256", "font_inventory_sha256", "cpu", "fixed_env"),
                      check_tools=True, skip_engine_tool=False)
    changed = "no_mktex_tfm" if args.factor == "missing-tfm" else "uncompressed_fmt"
    report = {"case": case["id"], "factor": args.factor, "inputs_sha256": ref["inputs_sha256"],
              "baseline_sha256": bench.digest(args.baseline), "baseline_median_s": ref["median_s"],
              "conditions": {"default": [], changed: []}, "oracle_matched": True}
    with tempfile.TemporaryDirectory(prefix="xetex-format-") as tmp:
        other_fmt, flags = fmt, ["-no-mktex=tfm"]
        if args.factor == "format-storage":
            other_fmt, flags = materialize(fmt, Path(tmp) / "cache"), []
            report["format_bytes"] = {"gzip": fmt.stat().st_size, "plain": other_fmt.stat().st_size}
            report["plain_format_sha256"] = bench.digest(other_fmt)

        def one(label, _):
            alt = label == changed
            result = trial(case, engine, other_fmt if alt else fmt, ref, flags if alt else [], args.timeout)
            print(f"{label}: {result['wall_s']:.3f} s; {sum(result['missfont_log'].values())} missfont.log lines", flush=True)
            return result

        report["conditions"] = paired_trials(("default", changed), one, warmups=0, pairs=args.repeats)
    report["medians_s"] = {k: statistics.median(x["wall_s"] for x in v)
                           for k, v in report["conditions"].items()}
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
