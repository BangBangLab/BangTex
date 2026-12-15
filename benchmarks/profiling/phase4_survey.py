"""Measure first and repeated XeLaTeX recipes. Keep probes out of timing gates."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from common import (bench, materialize, oracle_digest, require_new_output,
                    reset_bangtex_env, workflow, write_json_atomic)
from phase2 import PROJECTS

SURVEY = PROJECTS + ["cjk-paragraphs", "many-inputs", "edit-chapters", "edit-font",
                     "edit-image", "section-bibliographies", "two-column-paper"]


def boundary(data):
    # This is a profiling landmark, never a test for a safe checkpoint.
    for i, line in enumerate(data.splitlines(), 1):
        if re.match(rb"\s*\\begin\s*\{document\}", line):
            return i
    raise ValueError("no document landmark")


def run(case, args, engine, fmt):
    rounds = []
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp)
        inputs = bench.prepare(case, job)
        os.environ["BT_BODY_LINE"] = str(boundary((job / case["main"]).read_bytes()))
        trace = job / ".evidence/phase4.jsonl"
        for label in ["initial", "unchanged"]:
            xdv = []

            def timed(argv, cwd, timeout, **kwargs):
                step = bench.execute(argv, cwd, timeout, **kwargs)
                if argv[0] == engine:
                    xdv.append(bench.digest((cwd / case["main"]).with_suffix(".xdv")))
                return step

            sample, pdf = workflow.recipe(case, job, args, engine, fmt, timed, label=label)
            observed = workflow.observe(case, sample, pdf)
            info = dict(sample, xdv=xdv, oracle_sha256=oracle_digest(observed))
            if engine == args.probe:
                info["trace"] = [json.loads(s) for s in trace.read_text().splitlines()]
                trace.unlink()
                if len(info["trace"]) != case["passes"] or any(
                        not t["preamble_ns"] or not t["ls_R"]["calls"] for t in info["trace"]):
                    raise ValueError(f"{case['id']}: incomplete trace")
            rounds.append(info)
    return inputs, rounds


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", required=True)
    p.add_argument("--probe", required=True)
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--case", action="append")
    args = p.parse_args()
    require_new_output(args.output, p)
    args.timeout, args.mode = 240, "split"
    args.engine, args.probe = map(bench.executable, (args.engine, args.probe))
    args.format = args.format.resolve(strict=True)
    reset_bangtex_env({"BANGTEX_FMT_PREFETCH": "0"})
    cases = bench.select({**bench.catalog("full"), **bench.catalog("stress")}, args.case or SURVEY)
    report = dict(environment=bench.environment(args.engine, args.format, cases),
                  probe_sha256=bench.digest(Path(args.probe)), cases={})
    with tempfile.TemporaryDirectory() as tmp:
        plain = materialize(args.format, Path(tmp))
        report["plain_sha256"] = bench.digest(plain)
        for key, case in cases.items():
            entry = report["cases"][key] = {}
            for variant, engine, fmt in (("control", args.engine, plain),
                                         ("plain", args.probe, plain),
                                         ("gzip", args.probe, args.format)):
                digest, data = run(case, args, engine, fmt)
                if entry.setdefault("inputs_sha256", digest) != digest:
                    raise ValueError("input mismatch")
                if variant != "control":
                    for a, b in zip(entry["control"], data, strict=True):
                        if any(a[k] != b[k] for k in ("xdv", "oracle_sha256")):
                            raise ValueError(f"{key}: {variant} output mismatch")
                entry[variant] = data
            print(key, "matched", flush=True)
            write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
