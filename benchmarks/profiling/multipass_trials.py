"""Measure fixed-pass final-PDF-only workflows; include wrapper startup time."""

import argparse
from pathlib import Path
import statistics
import tempfile

from common import (TOOL, bench, load_json, multipass_cmd, paired_trials,
                    require_new_output, write_json_atomic)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", required=True)
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--pairs", type=int, default=4)
    args = p.parse_args()
    require_new_output(args.output, p)
    if args.pairs < 2 or args.pairs % 2:
        p.error("use an even positive pair count")
    exe, fmt = bench.executable(args.engine), args.format.resolve(strict=True)
    base = load_json(bench.ROOT / "baselines/repo-bc89c789-linux.json")
    ids = ["cross-references", "bibtex-citations", "ams-guide", "zb-review"]
    report = {"protocol": "clean work dirs; alternate PDF every pass / final pass only",
              "engine_sha256": bench.digest(Path(exe)), "format_sha256": bench.digest(fmt),
              "pairs": args.pairs, "cases": {}}
    for key, case in bench.select(bench.catalog(), ids).items():
        ref = base["cases"][key]

        def one(mode, _):
            with tempfile.TemporaryDirectory() as temp:
                job = Path(temp)
                if bench.prepare(case, job) != ref["inputs_sha256"]:
                    raise ValueError("changed workload: " + key)
                if mode == "every":
                    opts = argparse.Namespace(mode="pdf", timeout=240)
                    sample, pdf = bench.compile_once(case, job, opts, exe, fmt)
                    wall = sample["total_s"]
                else:
                    cmd = multipass_cmd(case, job, tool=TOOL, engine=exe, fmt=fmt,
                                        python_prefix=True)
                    wall = bench.timed(cmd, job, 240)
                    pdf = (job / case["main"]).with_suffix(".pdf")
                observed = bench.fingerprint(pdf, case)
                if observed != ref["oracle"]:
                    raise ValueError(f"{key} {mode}: {bench.differences(ref['oracle'], observed)}")
                return wall

        samples = paired_trials(("every", "last"), one, warmups=0, pairs=args.pairs)
        med = {mode: statistics.median(v) for mode, v in samples.items()}
        print(key, med, flush=True)
        report["cases"][key] = {"samples_s": samples, "median_s": med, "oracle_matched": True}
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
