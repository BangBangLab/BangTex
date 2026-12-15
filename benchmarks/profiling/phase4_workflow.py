"""Measure complete fixed-pass workflows in alternating order, including cache startup."""

import argparse
import os
from pathlib import Path
import tempfile

from common import (GUARD, TOOL, bench, break_even, charge_fmt_cache, load_json, metrics,
                    multipass_cmd, oracle_digest, paired_trials, require_new_output,
                    reset_bangtex_env, split_preamble, strip_oracle, tool_digests,
                    validate_baseline, workflow, write_json_atomic)


# These splits are reviewed fixtures. Never guess the boundary of a user's document.
HEADERS = {"polyglot-math": 8, "math-layout": 4, "bibtex-citations": 1,
           "edit-chapters": 1, "edit-font": 1, "edit-image": 2}
CASES = ["polyglot-math", "bibtex-citations", "ieee-paper"]
MODES = ["gzip", "plain", "last", "last_plain", "prefetch"]


def organize(case, job):
    digest = bench.prepare(case, job)
    if case["id"] in HEADERS:
        split_preamble(job / case["main"], HEADERS[case["id"]],
                       expect_next=r"\begin{document}")
    return digest


def wrapper(case, job, args, mode, cache):
    if case.get("tools"):
        raise ValueError("this recipe needs the standard workflow")
    argv = multipass_cmd(
        case, job, tool=TOOL, engine=args.engine, fmt=args.format,
        format_cache=cache if mode == "last_plain" else None,
        preamble_cache=cache if mode == "preamble" else None,
        preamble_config=(job / "pre.json") if mode == "preamble" else None,
    )
    result = bench.execute(argv, job, args.timeout)
    if "cache unavailable" in result.output:
        raise ValueError(result.output[:500])
    sample = dict(total_s=result.seconds, cpu_s=result.user + result.system, peak_kib=result.peak_kib)
    if mode == "preamble":
        for label in ("hit", "built"):
            if "preamble cache " + label in result.output:
                sample["cache"] = label
                break
        else:
            raise ValueError("no cache status")
    return sample


def measure(case, job, args, mode, cache):
    reset_bangtex_env({"BANGTEX_FMT_PREFETCH": "1" if mode == "prefetch" else "0"})
    if mode in ("last", "last_plain", "preamble"):
        sample = wrapper(case, job, args, mode, cache)
    else:
        fmt, prep = args.format, None
        if mode == "plain":
            fmt, prep = charge_fmt_cache(fmt, cache, job, args.timeout)
        raw, _ = workflow.recipe(case, job, args, args.engine, fmt, bench.execute)
        sample = dict(total_s=raw["total_s"], cpu_s=raw["cpu_user_s"] + raw["cpu_system_s"],
                      peak_kib=raw["peak_kib"])
        if prep:
            sample["verify_or_build_s"] = prep.seconds
            sample["total_s"] += prep.seconds
            sample["cpu_s"] += prep.user + prep.system
            sample["peak_kib"] = max(sample["peak_kib"], prep.peak_kib)
    if cache.exists():
        sample["cache_bytes"] = sum(p.stat().st_size for p in cache.rglob("*") if p.is_file())
    output = bench.fingerprint((job / case["main"]).with_suffix(".pdf"), case)
    return sample, oracle_digest(output)


def summary(samples):
    result = {}
    for label, runs in samples.items():
        result[label] = {stage: metrics([run[stage] for run in runs])
                         for stage in ("initial", "unchanged")}
    for label, baseline in (("plain", "gzip"), ("last_plain", "last"), ("preamble", "last_plain")):
        if label not in result:
            continue
        a, b = result[baseline], result[label]
        first = b["initial"]["median_s"] - a["initial"]["median_s"]
        saving = a["unchanged"]["median_s"] - b["unchanged"]["median_s"]
        b["break_even_vs"] = baseline
        b["additional_hits_to_break_even"] = break_even(first, saving)
    return result


def trials(case, args, reference):
    modes = MODES + (["preamble"] if case["id"] in HEADERS else [])
    expected = oracle_digest(strip_oracle(reference["oracle"]))

    def one(mode, _):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job"
            job.mkdir()
            if organize(case, job) != reference["inputs_sha256"]:
                raise ValueError("source mismatch")
            run = {}
            for stage in ("initial", "unchanged"):
                sample, observed = measure(case, job, args, mode, Path(tmp) / "cache")
                if observed != expected:
                    raise ValueError(f"{case['id']} {mode} {stage}: output mismatch")
                if mode == "preamble" and sample["cache"] != ("built" if stage == "initial" else "hit"):
                    raise ValueError(f"unexpected cache state: {sample}")
                run[stage] = sample
            return run

    samples = paired_trials(modes, one, warmups=1, pairs=6,
                            on_round=lambda i: print(case["id"], i, flush=True))
    return dict(samples=samples, summary=summary(samples), oracle_sha256=expected,
                original_inputs_sha256=reference["inputs_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=CASES + ["math-layout"])
    args = parser.parse_args()
    require_new_output(args.output, parser)
    args.engine = bench.executable(args.engine)
    args.format = args.format.resolve(strict=True)
    args.mode, args.timeout = "pdf", 240
    reset_bangtex_env()
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    baseline = load_json(args.baseline)
    env = bench.environment(args.engine, args.format, cases)
    try:
        validate_baseline(baseline, env)
    except ValueError as exc:
        parser.error(str(exc))
    report = dict(environment=env, tool_sha256=bench.digest(TOOL), tools=tool_digests(TOOL),
                  cpu_affinity=sorted(os.sched_getaffinity(0)),
                  baseline_sha256=bench.digest(args.baseline), cases={})
    for key, case in cases.items():
        report["cases"][key] = trials(case, args, baseline["cases"][key])
        write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
