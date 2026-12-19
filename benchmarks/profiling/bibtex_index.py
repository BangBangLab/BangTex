#!/usr/bin/env python3
"""Compare a fixed multipass recipe, including every scheduled BibTeX call."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

import phase11_preamble as cases


def measure(name, args):
    with tempfile.TemporaryDirectory(prefix="bt-bib-") as tmp:
        root = Path(tmp)
        job, server = root / "job", root / "server"
        catalog = cases.bench.catalog("full")
        main, prefix, passes, _ = cases.stage_case(name, catalog, job, None)
        tasks = cases.bench.workflow.tools(catalog[name])
        doc = job / main
        argv = [str(cases.MULTIPASS), "--engine", str(args.engine),
                "--format", str(args.format), "--passes", str(passes)]
        for task in tasks:
            if task["name"] != "bibtex":
                raise ValueError("requires only BibTeX jobs")
            argv.extend(["--bibtex-after", f"{task['after']}:{task.get('stem', doc.stem)}"])
        if args.audited:
            doc, cfg = cases.split_audited_preamble(job, main, prefix)
            argv += ["--zygote", str(server), "--preamble-config", str(cfg),
                     "--preamble-cache", str(root / "cache")]
        elif prefix:
            raise ValueError("use --audited for projects with a class prefix")
        env = cases.base_env()
        samples = {"stock": [], "early": []}
        early_flags = ["--preload-bibtex-index"]
        if args.prestart_pdf:
            early_flags.append("--prestart-pdf")
        reference = None
        try:
            for i in range(args.pairs + 1):
                for mode in (("stock", "early") if i % 2 else ("early", "stock")):
                    cmd = [*argv, *(early_flags if mode == "early" else []), str(doc)]
                    t0 = time.perf_counter_ns()
                    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=120)
                    elapsed = (time.perf_counter_ns() - t0) / 1e6
                    if (proc.returncode or b"warning:" in proc.stderr or
                            (args.audited and i and b"preamble cache hit" not in proc.stderr)):
                        raise RuntimeError((proc.returncode, proc.stderr, proc.stdout[-500:]))
                    if i:
                        files = {str(p.relative_to(job)): cases.sha256_file(p) for p in job.rglob("*")
                                 if p.is_file() and p.suffix in (".pdf", ".xdv", ".aux", ".bbl", ".blg", ".log")}
                        files.update(stdout=sha256(proc.stdout).hexdigest(), stderr=sha256(proc.stderr).hexdigest())
                        if reference is None:
                            reference = files
                        elif files != reference:
                            raise RuntimeError([k for k in set(files) | set(reference) if files.get(k) != reference.get(k)])
                        samples[mode].append(round(elapsed, 2))
        finally:
            if args.audited:
                cases.bz.stop_supervisor(server)
        stock, early = samples.values()
        return dict(ms=samples, sha256=reference, wins=sum(a > b for a, b in zip(stock, early)),
                    median_ms={m: round(statistics.median(t), 2) for m, t in samples.items()},
                    reduction_pct=round((1 - statistics.median(early) / statistics.median(stock)) * 100, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--audited", action="store_true")
    parser.add_argument("--prestart-pdf", action="store_true",
                        help="also prestart the final PDF driver for the candidate")
    parser.add_argument("case", nargs="+")
    options = parser.parse_args()
    options.engine = options.engine.resolve(strict=True)
    options.format = options.format.resolve(strict=True)
    os.environ.update(cases.base_env())
    for case in options.case:
        print(json.dumps({case: measure(case, options)}), flush=True)
