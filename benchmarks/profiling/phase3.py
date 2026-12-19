"""Compare an uninstrumented candidate against the frozen synchronous build."""

import argparse
import os
from pathlib import Path
import tempfile

from common import (bench, comparison, is_improvement, is_regression, load_json, materialize,
                    oracle_digest, paired_trials, require_new_output, reset_bangtex_env,
                    validate_baseline, write_json_atomic)
from phase2 import PROJECTS, checked

# Only actual upstream documents qualify. Keep the synthetic and complex
# local recipes in the regression set, even if they show a larger gain.
REAL = {"thu-dissertation", "beamer-conference", "chess-lecture", "exam-table",
        "ams-guide", "ieee-paper"}


def gate(cases):
    improved, regressions = [], []
    for key, item in cases.items():
        diff = comparison(item["samples"], "candidate")
        if diff["pairs"] != 6:
            raise ValueError("six alternating pairs required")
        if key in REAL and is_improvement(diff):
            improved.append(key)
        if is_regression(diff):
            regressions.append(key)
    return dict(improved=improved, investigate_regressions=regressions,
                timing_passed=set(PROJECTS).issubset(cases) and len(improved) >= 2 and not regressions)


def measure(case, args, ref, plain):
    variants = {"before": (args.before, args.format, False),
                "candidate": (args.engine, args.format, True)}
    if args.action == "xdv":
        variants.update(off=(args.engine, args.format, False),
                        cached=(args.engine, plain, True), sync_plain=(args.before, plain, False))
    elif args.action == "plain":
        variants["before"] = (args.before, plain, False)
    elif args.action == "off":
        variants["candidate"] = (args.engine, args.format, False)
    result = dict(inputs_sha256=ref["inputs_sha256"], oracle_sha256=oracle_digest(ref["oracle"]))
    if args.action == "xdv":
        hashes = {}
        for label, (engine, fmt, on) in variants.items():
            reset_bangtex_env({"BANGTEX_FMT_PREFETCH": "1" if on else "0"})
            hashes[label] = checked(case, args, ref, engine, fmt, "split")["xdv"]
        if any(value != hashes["before"] for value in hashes.values()):
            raise ValueError(f"{case['id']}: XDV mismatch {hashes}")
        return dict(result, xdv=hashes["before"], matched=list(hashes))

    def one(label, _):
        engine, fmt, on = variants[label]
        # Unset now selects the engine default, which may use a worker.
        reset_bangtex_env(None if args.action == "default" else
                          {"BANGTEX_FMT_PREFETCH": "1" if on else "0"})
        return checked(case, args, ref, engine, fmt)

    samples = paired_trials(variants, one, warmups=1, pairs=6,
                            on_round=lambda i: print(case["id"], i, flush=True))
    return dict(result, samples=samples, comparison=comparison(samples, "candidate"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["timing", "plain", "off", "xdv", "default"])
    p.add_argument("--before", required=True)
    p.add_argument("--engine", required=True)
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--baseline", type=Path, default=bench.ROOT / "baselines/phase0-linux.json")
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--case", action="append")
    args = p.parse_args()
    require_new_output(args.output, p)
    args.format = args.format.resolve(strict=True)
    args.before, args.engine = bench.executable(args.before), bench.executable(args.engine)
    cases = bench.select(bench.catalog("full"), args.case or PROJECTS)
    env = bench.environment(args.before, args.format, cases)
    base = load_json(args.baseline)
    try:
        validate_baseline(base, env)
    except ValueError as exc:
        p.error(str(exc))
    report = dict(action=args.action, environment=env, candidate_sha256=bench.digest(Path(args.engine)),
                  cpu_affinity=sorted(os.sched_getaffinity(0)), baseline_sha256=bench.digest(args.baseline),
                  cases={})
    with tempfile.TemporaryDirectory() as temp:
        plain = None
        if args.action in ("plain", "xdv"):
            plain = materialize(args.format, Path(temp) / "cache")
            report["plain_sha256"] = bench.digest(plain)
        for key, case in cases.items():
            if key not in PROJECTS:
                p.error("select a fixed Phase 3 recipe")
            result = measure(case, args, base["cases"][key], plain)
            report["cases"][key] = result
            print(key, result.get("comparison", "matched"), flush=True)
            if args.action == "timing":
                report["gate"] = gate(report["cases"])
            write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
