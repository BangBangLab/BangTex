"""Paired benchmark for xdvipdfmx preview compression levels (-z 9, 1, 0, 33)."""

import argparse
import os
from pathlib import Path
import shutil
import statistics
import tempfile
import time

from common import (bench, comparison, execution, load_json, metrics, oracle,
                    paired_trials, require_new_output, reset_bangtex_env,
                    strip_oracle, validate_baseline, workflow,
                    write_json_atomic)


CASES = (
    "startup-page",
    "thu-dissertation",
    "indexed-handbook",
    "image-atlas",
    "beamer-conference",
    "polyglot-math",
    "exam-table",
)
LEVELS = (9, 1, 0)


def label_for(level):
    return f"z{level}"


def driver_args(level):
    if level == 9:
        return []
    return [f"-output-driver=xdvipdfmx -q -E -z {level}"]


def measure_poppler(pdf):
    t0 = time.perf_counter()
    info = oracle._run("pdfinfo", str(pdf))
    t1 = time.perf_counter()
    oracle._run("pdftoppm", "-r", str(oracle.DPI), str(pdf))
    t2 = time.perf_counter()
    return dict(
        pdfinfo_s=t1 - t0,
        pdftoppm_96dpi_s=t2 - t1,
        poppler_total_s=t2 - t0,
        pdfinfo_bytes=len(info),
    )


def run_case(case, engine, fmt, level, expected_oracle, timeout):
    stem = Path(case["main"]).stem
    extra = driver_args(level)
    tex_base = execution.xelatex_cmd(engine, case["main"], fmt, extra=extra)
    with tempfile.TemporaryDirectory(prefix=f"bt-z{level}-") as tmp:
        job = Path(tmp)
        inputs_sha = bench.prepare(case, job)
        total_s = 0.0
        cpu_s = 0.0
        peak_kib = 0
        pass_s = []
        for n in range(1, case["passes"] + 1):
            step = execution.execute(tex_base, job, timeout)
            total_s += step.seconds
            cpu_s += step.user + step.system
            peak_kib = max(peak_kib, step.peak_kib)
            pass_s.append(step.seconds)
            for task in workflow.tools(case):
                if task["after"] == n:
                    tool = task["name"]
                    tstep = execution.execute(
                        [tool, *workflow.tool_args(tool, task.get("stem", stem))],
                        job, task.get("timeout") or timeout)
                    total_s += tstep.seconds
                    cpu_s += tstep.user + tstep.system
                    peak_kib = max(peak_kib, tstep.peak_kib)
        pdf = job / (stem + ".pdf")
        pdf_bytes = pdf.stat().st_size
        observed = oracle.fingerprint(pdf, case)
        if strip_oracle(observed) != strip_oracle(expected_oracle):
            diffs = bench.differences(strip_oracle(expected_oracle), strip_oracle(observed))
            raise ValueError(f"{case['id']} z={level} oracle mismatch: {'; '.join(diffs)}")
        poppler = measure_poppler(pdf)
    return dict(
        inputs_sha256=inputs_sha,
        total_s=total_s,
        cpu_s=cpu_s,
        peak_kib=peak_kib,
        pass_s=pass_s,
        pdf_bytes=pdf_bytes,
        poppler=poppler,
    )


def measure_split_driver(case, engine, fmt, levels, timeout):
    """Run TeX once in -no-pdf mode per pass, then time xdvipdfmx alone across levels."""
    stem = Path(case["main"]).stem
    tex = execution.xelatex_cmd(engine, case["main"], fmt, no_pdf=True)
    with tempfile.TemporaryDirectory(prefix="bt-zsplit-") as tmp:
        job = Path(tmp)
        bench.prepare(case, job)
        for n in range(1, case["passes"] + 1):
            execution.execute(tex, job, timeout)
            for task in workflow.tools(case):
                if task["after"] == n:
                    tool = task["name"]
                    execution.execute(
                        [tool, *workflow.tool_args(tool, task.get("stem", stem))],
                        job, task.get("timeout") or timeout)
        xdv = job / (stem + ".xdv")
        xdv_bytes = xdv.stat().st_size
        driver_bin = str(Path(engine).resolve().parent / "xdvipdfmx")
        if not Path(driver_bin).exists():
            driver_bin = bench.executable("xdvipdfmx")
        labels = [label_for(lv) for lv in levels]

        def one(label, _):
            lv = int(label[1:])
            out_pdf = job / f"{stem}.{label}.pdf"
            out_pdf.unlink(missing_ok=True)
            cmd = [driver_bin, "-q", "-E", *([] if lv == 9 else ["-z", str(lv)]),
                   "-o", str(out_pdf), str(xdv)]
            step = execution.execute(cmd, job, timeout)
            return dict(total_s=step.seconds, cpu_s=step.user + step.system,
                        peak_kib=step.peak_kib, pdf_bytes=out_pdf.stat().st_size)

        samples = paired_trials(labels, one, warmups=1, pairs=6, alternating=False)
        summary = {}
        for label in labels:
            row = metrics(samples[label])
            row["pdf_bytes"] = samples[label][0]["pdf_bytes"]
            if label != "z9":
                row["vs_z9"] = comparison(samples, label, baseline_key="z9")
                row["size_ratio_vs_z9"] = row["pdf_bytes"] / samples["z9"][0]["pdf_bytes"]
            summary[label] = row
        return dict(xdv_bytes=xdv_bytes, samples=samples, summary=summary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--case", action="append", dest="cases")
    p.add_argument("--level", action="append", type=int, dest="levels")
    p.add_argument("--pairs", type=int, default=6)
    p.add_argument("--warmups", type=int, default=1)
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p)
    if args.pairs < 2 or args.pairs % 2:
        p.error("--pairs must be a positive even integer")

    reset_bangtex_env(fixed=True)
    engine = bench.executable(args.engine)
    fmt = args.format.resolve(strict=True)
    base = load_json(args.baseline)
    catalog = bench.catalog("full")
    selected = tuple(args.cases) if args.cases else CASES
    levels = tuple(args.levels) if args.levels else LEVELS
    if 9 not in levels:
        p.error("--level must include baseline 9")
    for cid in selected:
        if cid not in catalog:
            p.error(f"unknown case: {cid}")

    env = bench.environment(engine, fmt, {cid: catalog[cid] for cid in selected})
    validate_baseline(base, env)

    labels = [label_for(lv) for lv in levels]
    report = {
        "environment": {
            "engine": str(engine),
            "engine_sha256": env["engine_sha256"],
            "format_sha256": env["format_sha256"],
            "baseline_sha256": bench.digest(args.baseline),
            "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
            "xdvipdfmx": bench.command_text(["xdvipdfmx", "--version"]).splitlines()[0],
        },
        "pairs": args.pairs,
        "warmups": args.warmups,
        "levels": list(levels),
        "cases": {},
    }

    for cid in selected:
        case = catalog[cid]
        ref_oracle = base["cases"][cid]["oracle"]
        print(f"=== {cid} (passes={case['passes']}) ===", flush=True)

        def one(label, _):
            lv = int(label[1:])
            res = run_case(case, engine, fmt, lv, ref_oracle, args.timeout)
            print(f"  {cid} {label}: wall={res['total_s']:.3f}s pdf={res['pdf_bytes']/1024:.1f}KiB "
                  f"poppler={res['poppler']['poppler_total_s']:.3f}s", flush=True)
            return res

        samples = paired_trials(labels, one, warmups=args.warmups, pairs=args.pairs,
                                alternating=(len(labels) == 2))
        summary = {}
        z9_bytes = samples["z9"][0]["pdf_bytes"]
        for label in labels:
            row = metrics(samples[label])
            row["pdf_bytes"] = samples[label][0]["pdf_bytes"]
            row["size_ratio_vs_z9"] = row["pdf_bytes"] / z9_bytes
            row["median_poppler_s"] = statistics.median(s["poppler"]["poppler_total_s"] for s in samples[label])
            row["median_pdftoppm_s"] = statistics.median(s["poppler"]["pdftoppm_96dpi_s"] for s in samples[label])
            if label != "z9":
                row["vs_z9"] = comparison(samples, label, baseline_key="z9")
            summary[label] = row

        split = measure_split_driver(case, engine, fmt, levels, args.timeout)
        report["cases"][cid] = {
            "passes": case["passes"],
            "oracle_matched": True,
            "pipeline_samples": samples,
            "pipeline_summary": summary,
            "split_driver": split,
        }

    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
