"""Pair the previous and current preamble checks on exactly the same cache entry."""

import argparse
import os
from pathlib import Path
import shutil
import tempfile
import time

from common import (TOOL, TOOL_FILES as FILES, bench, comparison, is_regression,
                    load_tool_module, metrics, oracle_digest, paired_trials, require_new_output,
                    strip_oracle, tool_digests, validate_positive_finite,
                    write_json_atomic as write)
from phase5 import metadata, phase4_workflow, switches
from phase7 import PROFILES, change_body, invoke, split_header

CASES = [*PROFILES, "polyglot-math", "bibtex-citations"]


def score(samples, expected="hit"):
    if set(samples) != {"before", "candidate"} or any(len(v) != 6 for v in samples.values()):
        raise ValueError("expected six pairs")
    rows = [item for group in samples.values() for item in group]
    if (any(item["cache"] != expected for item in rows)
            or len({item["oracle_sha256"] for item in rows}) != 1):
        raise ValueError("invalid time, cache miss or changed output")
    validate_positive_finite((item["total_s"] for item in rows),
                             "invalid time, cache miss or changed output")
    diff = comparison(samples, "candidate")
    return dict(**diff, **{key: metrics(group) for key, group in samples.items()},
                recheck=is_regression(diff))


def module(tool):
    return load_tool_module(tool, "preamble")


def paired(run, expected="hit"):
    samples = paired_trials(("before", "candidate"), lambda key, _: run(key),
                            warmups=1, pairs=6)
    return dict(samples=samples, summary=score(samples, expected))


def queries(args, job):
    """Measure both Fontconfig programs and every config hash, without TeX."""
    old, current = module(args.before), module(args.candidate)

    def run(variant):
        start = time.perf_counter()
        if variant == "before":
            state = old.font_state(job)
        else:
            with current.ThreadPoolExecutor(max_workers=1) as worker:
                pending = current.start_check(worker, current.font_inventory, job)
                state = current.font_state(job, pending)
        return dict(total_s=time.perf_counter()-start, cache="none", oracle_sha256=oracle_digest(state),
                    config_files=len(state[1]))

    return paired(run, "none")


def measure(case, args, root, reference):
    key = case["id"]
    job, cache, original = root / "job", root / "cache", root / "initial"
    job.mkdir()
    args.final_only = key not in PROFILES
    if key in PROFILES:
        source = bench.prepare(case, job)
        split_header(case, job)
    else:
        source = phase4_workflow.organize(case, job)
    if source != reference["inputs_sha256"]:
        raise ValueError("input differs from local reference")
    args.tool = args.before
    initial, observed = invoke(case, job, args, cache, "profile", "initial")
    if observed["pdf"] != strip_oracle(reference["oracle"]):
        raise ValueError("baseline PDF differs")
    shutil.copytree(job, original)
    checks = {k: module(getattr(args, k)) for k in ("before", "candidate")}
    snapshot, = (cache / "classes").glob("*/*.fmt")

    def prepare(variant):
        start = time.perf_counter()
        fmt, hit = checks[variant].materialize(args.engine, args.format, job / case["main"],
                                              job / "pre.json", cache / "classes")
        elapsed = time.perf_counter() - start
        if not hit or fmt != snapshot:
            raise ValueError("the format or identity changed")
        return dict(total_s=elapsed, cache="hit", oracle_sha256=bench.digest(fmt))

    def command(variant):
        # Restore the same complete prior state before *each* invocation.
        shutil.rmtree(job)
        shutil.copytree(original, job)
        if stage == "body":
            change_body(case, job)
        args.tool = getattr(args, variant)
        item, _ = invoke(case, job, args, cache, "profile", stage)
        if item["bytes"] != initial["bytes"]:
            raise ValueError("unexpected new cache generation")
        return item

    result = dict(inputs_sha256=source, pdf_policy="last" if args.final_only else "every",
                  format_bytes=snapshot.stat().st_size, passes=case["passes"], stages={})
    for stage in ["prepare", "unchanged"] + (["body"] if key in PROFILES else []):
        row = paired(prepare if stage == "prepare" else command)
        result["stages"][stage] = row
        print(key, stage, row["summary"], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--config-log", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--host-id", required=True)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, default=TOOL)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--queries-only", action="store_true")
    args = parser.parse_args()
    require_new_output(args.output, parser, "choose a new output")
    args.engine = bench.executable(args.engine)
    args.format, args.before = args.format.resolve(strict=True), args.before.resolve(strict=True)
    args.candidate = args.candidate.resolve(strict=True)
    args.timeout, args.command = 240, "phase8-font"
    switches("default")
    os.environ.update(bench.FIXED_ENV)
    if args.queries_only and args.case:
        parser.error("--queries-only uses an empty working directory")
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    report, ref = metadata(args, cases)
    report.update(warmups=1, pairs=6, order="AB/BA", tools={
        k: tool_digests(getattr(args, k)) for k in ("before", "candidate")})
    if any(report["tools"]["before"][k] != report["tools"]["candidate"][k]
           for k in ("bangtex_format_cache.py", "bangtex-multipass")):
        parser.error("keep the CLI and plain format cache fixed")
    if args.queries_only:
        report["command"] = "phase8-queries"
        with tempfile.TemporaryDirectory() as tmp:
            report["cases"]["fontconfig"] = queries(args, Path(tmp))
        report["complete"] = True
        write(args.output, report)
        return
    for key, case in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            report["cases"][key] = measure(case, args, Path(tmp), ref["cases"][key])
        write(args.output, report)
    report["complete"] = True
    write(args.output, report)


if __name__ == "__main__":
    main()
