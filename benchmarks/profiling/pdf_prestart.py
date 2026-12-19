#!/usr/bin/env python3
"""Measure the full multipass CLI on converged one-pass PDF jobs."""

import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

import phase11_preamble as cases
import bangtex_pdf


def measure(name, args):
    with tempfile.TemporaryDirectory(prefix="bt-pdf-bench-") as tmp:
        root = Path(tmp)
        job, server = root / "job", root / "server"
        main, prefix, passes, tools = cases.stage_case(name, cases.bench.catalog("full"), job, None)
        doc = job / main
        if not bangtex_pdf.supported(args.engine, doc):
            raise RuntimeError("benchmark needs supported multicore Linux and an adjacent driver")
        argv = [str(cases.MULTIPASS), "--engine", str(args.engine),
                "--format", str(args.format), "--passes", "1"]
        if args.audited:
            doc, cfg = cases.split_audited_preamble(job, main, prefix)
            prefix = ""
            argv += ["--zygote", str(server), "--preamble-config", str(cfg),
                     "--preamble-cache", str(root / "cache")]
        elif prefix:
            raise ValueError("use --audited for cases requiring a class prefix")
        env = cases.base_env()
        ref = cases.run_multipass_engine(job, args.engine, args.format, main,
                                         prefix, passes, tools, env)
        expected = cases.sha256_file(ref)
        samples = {"stock": [], "early": []}
        try:
            for i in range(args.pairs + 1):
                for mode in (("stock", "early") if i % 2 else ("early", "stock")):
                    ref.unlink()
                    cmd = [*argv, *(["--prestart-pdf"] if mode == "early" else []), str(doc)]
                    t0 = time.perf_counter_ns()
                    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=120)
                    elapsed = (time.perf_counter_ns() - t0) / 1e6
                    if (proc.returncode or b"warning:" in proc.stderr or
                            (args.audited and i and b"preamble cache hit" not in proc.stderr)):
                        raise RuntimeError((proc.returncode, proc.stderr, proc.stdout[-500:]))
                    if cases.sha256_file(ref) != expected:
                        raise RuntimeError(f"{name} {mode} PDF mismatch in pair {i}")
                    if i:
                        samples[mode].append(round(elapsed, 2))
        finally:
            if args.audited:
                cases.bz.stop_supervisor(server)
        stock, early = samples.values()
        return dict(ms=samples, sha256=expected, wins=sum(a > b for a, b in zip(stock, early)),
                    median_ms={m: round(statistics.median(t), 2) for m, t in samples.items()},
                    reduction_pct=round((1 - statistics.median(early) / statistics.median(stock)) * 100, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--audited", action="store_true")
    parser.add_argument("case", nargs="+")
    options = parser.parse_args()
    options.engine = options.engine.resolve(strict=True)
    options.format = options.format.resolve(strict=True)
    os.environ.update(cases.base_env())
    for case in options.case:
        print(json.dumps({case: measure(case, options)}), flush=True)
