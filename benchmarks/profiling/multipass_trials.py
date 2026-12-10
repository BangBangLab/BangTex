"""Measure fixed-pass final-PDF-only workflows; include wrapper startup time."""

import argparse
import json
from pathlib import Path
import statistics
import sys
import tempfile

from ablation import bench


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", required=True)
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--pairs", type=int, default=4)
    args = p.parse_args()
    if args.output.exists() or args.pairs < 2 or args.pairs % 2:
        p.error("use an even positive pair count and a new output path")
    exe, fmt = bench.executable(args.engine), args.format.resolve(strict=True)
    base = json.loads((bench.ROOT / "baselines/repo-bc89c789-linux.json").read_text())
    ids = ["cross-references", "bibtex-citations", "ams-guide", "zb-review"]
    report = {"protocol": "clean work dirs; alternate PDF every pass / final pass only",
              "engine_sha256": bench.digest(Path(exe)), "format_sha256": bench.digest(fmt),
              "pairs": args.pairs, "cases": {}}
    for key, case in bench.select(bench.catalog(), ids).items():
        samples = {"every": [], "last": []}
        for i in range(args.pairs):
            for mode in (("every", "last") if i % 2 == 0 else ("last", "every")):
                with tempfile.TemporaryDirectory() as temp:
                    job = Path(temp)
                    ref = base["cases"][key]
                    if bench.prepare(case, job) != ref["inputs_sha256"]:
                        raise ValueError("changed workload: " + key)
                    if mode == "every":
                        opts = argparse.Namespace(mode="pdf", timeout=240)
                        sample, pdf = bench.compile_once(case, job, opts, exe, fmt)
                        wall = sample["total_s"]
                    else:
                        cmd = [sys.executable, str(bench.ROOT.parent / "tools/bangtex-multipass"),
                               "--engine", exe, "--format", str(fmt), "--passes", str(case["passes"])]
                        if "bibtex_after_pass" in case:
                            cmd.extend(["--bibtex-after", str(case["bibtex_after_pass"])])
                        wall = bench.timed([*cmd, case["main"]], job, 240)
                        pdf = (job / case["main"]).with_suffix(".pdf")
                    observed = bench.fingerprint(pdf, case)
                    if observed != ref["oracle"]:
                        raise ValueError(f"{key} {mode}: {bench.differences(ref['oracle'], observed)}")
                    samples[mode].append(wall)
        med = {mode: statistics.median(v) for mode, v in samples.items()}
        print(key, med, flush=True)
        report["cases"][key] = {"samples_s": samples, "median_s": med, "oracle_matched": True}
    with args.output.open("x") as fp:
        json.dump(report, fp, indent=2)
        fp.write("\n")


if __name__ == "__main__":
    main()
