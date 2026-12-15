"""Phase 2. Measure complete recipes in fresh directories with the Phase 0 oracle."""

import argparse
import json
from pathlib import Path
import tempfile
import time

from common import (bench, comparison, is_improvement, is_regression, load_json, materialize,
                    oracle_digest, paired_trials, require_new_output, validate_baseline,
                    write_json_atomic)
from phase1 import run


PROJECTS = """startup-page macro-expansion thu-dissertation beamer-conference chess-lecture
exam-table ams-guide indexed-handbook polyglot-math ieee-paper""".split()
MACRO_PROJECTS = {"thu-dissertation", "beamer-conference", "chess-lecture"}


def gate(results):
    improved, regressions = [], []
    for key, result in results.items():
        diff = comparison(result["samples"], "macro")
        if diff["pairs"] < 6 or diff["pairs"] % 2:
            raise ValueError("at least six balanced pairs required")
        if key in MACRO_PROJECTS and is_improvement(diff):
            improved.append(key)
        if is_regression(diff):
            regressions.append(key)
    return dict(improved=improved, investigate_regressions=regressions,
                timing_passed=set(PROJECTS).issubset(results) and len(improved) >= 2 and not regressions)


def prepare(fmt, directory):
    start, cpu = time.perf_counter(), time.process_time()
    plain = materialize(fmt, directory)
    return plain, dict(wall_s=time.perf_counter() - start, cpu_s=time.process_time() - cpu)


def probe_data(job):
    trace = (job / ".evidence/token-probe.jsonl").read_text().splitlines()
    return {"trace": [json.loads(line) for line in trace]}


def checked(case, args, ref, engine, fmt, mode="pdf", collect=None):
    sample, inputs, observed = run(case, args, engine, fmt, mode, collect=collect)
    if inputs != ref["inputs_sha256"] or observed != ref["oracle"]:
        raise ValueError(f"{case['id']} {engine}: inputs or {bench.differences(ref['oracle'], observed)}")
    return sample


def measure(case, args, ref, variants, cache):
    labels = list(variants)

    def one(label, _):
        fmt, prep = args.format, None
        if label == "cache":
            fmt, prep = prepare(fmt, cache)
        sample = checked(case, args, ref, variants[label], fmt)
        if prep:
            sample["verify"] = prep
            sample["total_s"] += prep["wall_s"]
        return sample

    samples = paired_trials(labels, one, warmups=1, pairs=args.repeats,
                            alternating=(args.action == "macro"),
                            on_round=lambda i: print(case["id"], i, flush=True))
    return dict(samples=samples, inputs_sha256=ref["inputs_sha256"],
                oracle_sha256=oracle_digest(ref["oracle"]),
                comparisons={k: comparison(samples, k) for k in labels[1:]})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["macro", "format", "xdv"])
    p.add_argument("--before", required=True)
    p.add_argument("--engine")
    p.add_argument("--macro")
    p.add_argument("--probe")
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--baseline", type=Path, default=bench.ROOT / "baselines/phase0-linux.json")
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--case", action="append")
    args = p.parse_args()
    require_new_output(args.output, p)
    args.format = args.format.resolve(strict=True)
    variants = {"before": bench.executable(args.before)}
    if args.action != "format":
        if not args.macro:
            p.error("--macro required")
        variants["macro"] = bench.executable(args.macro)
    if args.action != "macro":
        if not args.engine:
            p.error("--engine required")
        variants["format"] = variants["cache"] = bench.executable(args.engine)
    if args.action == "xdv" and args.probe:
        variants["probe"] = variants["plain_probe"] = bench.executable(args.probe)
    args.repeats = 6 if args.action == "macro" else 3
    base = load_json(args.baseline)
    cases = bench.select(bench.catalog("full"), args.case or PROJECTS)
    env = bench.environment(variants["before"], args.format, cases)
    try:
        validate_baseline(base, env)
    except ValueError as exc:
        p.error(str(exc))
    report = dict(environment=env, baseline_sha256=bench.digest(args.baseline), action=args.action,
                  engines={k: bench.digest(Path(v)) for k, v in variants.items()}, cases={})
    with tempfile.TemporaryDirectory() as directory:
        cache = None
        if "cache" in variants:
            preparations = []
            for i in range(3):
                cache = Path(directory) / str(i)
                plain, cost = prepare(args.format, cache)
                preparations.append(cost)
            report.update(prepare=preparations, gzip_bytes=args.format.stat().st_size,
                          plain_bytes=plain.stat().st_size, plain_sha256=bench.digest(plain))
        for key, case in cases.items():
            ref = base["cases"][key]
            if case.get("edits") or any(r.get("exit") for r in case.get("rounds", {}).values()):
                p.error("select successful fixed recipes")
            if args.action == "xdv":
                hashes, traces = {}, {}
                for label, engine in variants.items():
                    fmt = plain if label in ("cache", "plain_probe") else args.format
                    collect = probe_data if label.endswith("probe") else None
                    sample = checked(case, args, ref, engine, fmt, "split", collect)
                    hashes[label] = sample["xdv"]
                    if collect:
                        traces[label] = sample["trace"]
                        if len(traces[label]) != len(hashes[label]):
                            raise ValueError(f"{key}: missing probe data")
                if traces:
                    for left, right in zip(traces["probe"], traces["plain_probe"], strict=True):
                        if (left["calls"] != right["calls"] or
                                {k: v["count"] for k, v in left["branches"].items()} !=
                                {k: v["count"] for k, v in right["branches"].items()}):
                            raise ValueError(f"{key}: scanner counts differ")
                if any(x != hashes["before"] for x in hashes.values()):
                    raise ValueError(f"{key}: different XDV {hashes}")
                result = dict(xdv=hashes["before"], traces=traces, oracle_sha256=oracle_digest(ref["oracle"]))
            else:
                result = measure(case, args, ref, variants, cache)
            report["cases"][key] = result
            print(key, result.get("comparisons", "matched"), flush=True)
            if args.action == "macro":
                report["gate"] = gate(report["cases"])
            write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
