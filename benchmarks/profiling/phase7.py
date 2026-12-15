"""Phase 7: compare complete CLI jobs and verify opt-in class snapshots."""

import argparse
import os
from pathlib import Path
import shutil
import tempfile

from common import (GUARD, TOOL, bench, break_even, comparison, metrics, multipass_cmd,
                    oracle_digest, paired_trials, require_new_output, split_preamble,
                    strip_oracle, tool_digests, validate_positive_finite, workflow,
                    write_json_atomic as write)
from phase5 import metadata, switches
from phase6_history import changes as history_changes
from oracle import file_state, links, pass_record


# Reviewed landmarks in the hash-checked, prepared copies only. Keep the
# injected THU fallback hook in its original position before the class.
PROFILES = {"thu-dissertation": (6, "thu-master-fandol"), "exam-table": (28, "scrartcl")}
CASES = list(PROFILES) + ["beamer-conference", "chess-lecture", "bilingual-thesis",
                           "section-bibliographies", "polyglot-math", "bibtex-citations"]
STAGES = ("initial", "unchanged", "body", "rebuild")


def split_header(case, job):
    n, profile = PROFILES[case["id"]]
    split_preamble(job / case["main"], n, profile=profile, preserve_lines=True,
                   expect_last=r"\documentclass")


def change_body(case, job):
    if case["id"] == "thu-dissertation":
        rel, old, new = next((p, o, n) for label, p, o, n in history_changes(case) if label == "last")
        path = job / rel
    else:
        path, old, new = job / case["main"], r"\begin{question}{8}", r"\begin{question}{9}"
    text = path.read_text()
    if text.count(old) != 1:
        raise ValueError("missing or ambiguous body edit")
    path.write_text(text.replace(old, new))


def cli(case, job, args, cache, variant):
    return multipass_cmd(
        case, job, tool=args.tool, engine=args.engine, fmt=args.format,
        format_cache=cache / "plain",
        preamble_cache=(cache / "classes") if variant == "profile" else None,
        preamble_config=(job / "pre.json") if variant == "profile" else None,
        pdf_every_pass=not args.final_only,
    )


def final(job, case):
    pdf = (job / case["main"]).with_suffix(".pdf")
    return dict(pdf=bench.fingerprint(pdf, case), links=links(pdf), files=file_state(job))


def invoke(case, job, args, cache, variant, stage):
    result = bench.execute(cli(case, job, args, cache, variant), job, args.timeout)
    state = ("built" if stage in ("initial", "rebuild") else "hit") if variant == "profile" else "plain"
    if ("cache unavailable" in result.output or
            (variant == "profile" and result.output.count("preamble cache " + state) != 1)
            or result.output.count("This is BangTex") != case["passes"]):
        raise ValueError(f"{case['id']} {stage}: unexpected CLI behavior: {result.output[:500]}")
    observed = final(job, case)
    observed["diagnostics"] = pass_record(job, result.output, result.code, {})["diagnostics"]
    return dict(total_s=result.seconds, cpu_s=result.user + result.system,
                peak_kib=result.peak_kib, cache=state, oracle_sha256=oracle_digest(observed),
                bytes=sum(p.stat().st_size for p in cache.rglob("*") if p.is_file())), observed


def score(samples):
    if set(samples) != {"plain", "profile"} or any(len(v) != 6 for v in samples.values()):
        raise ValueError("expected six balanced pairs")
    stats = {}
    for stage in STAGES:
        pair = {}
        for variant, runs in samples.items():
            items = [run[stage] for run in runs]
            expected = ("built" if stage in ("initial", "rebuild") else "hit") if variant == "profile" else "plain"
            if any(item["cache"] != expected for item in items):
                raise ValueError("invalid cache state or sample")
            validate_positive_finite((item["total_s"] for item in items),
                                     "invalid cache state or sample")
            pair[variant] = items
        if len({item["oracle_sha256"] for items in pair.values() for item in items}) != 1:
            raise ValueError("output changed across pairs")
        data = {k: metrics(v) for k, v in pair.items()}
        diff = comparison(dict(before=pair["plain"], candidate=pair["profile"]), "candidate")
        saving = -diff["delta_ms"]
        data.update(diff, meets_gate=(diff["wins"] >= 5 and round(diff["gain_pct"], 9) >= 10
                                     and saving > max(100, 2000*data["plain"]["stdev_s"])))
        stats[stage] = data
    return dict(stages=stats, hit_gate=all(stats[s]["meets_gate"] for s in ("unchanged", "body")),
                additional_hits_to_break_even=break_even(stats["initial"]["delta_ms"],
                                                         -stats["unchanged"]["delta_ms"]))


def timing(case, args, root, reference):
    source = root / "source"
    source.mkdir()
    digest = bench.prepare(case, source)
    if digest != reference["inputs_sha256"]:
        raise ValueError("upstream inputs changed")
    split_header(case, source)
    prior = strip_oracle(reference["oracle"])
    fingerprints = {}

    def one(variant, i):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            job, cache = Path(tmp) / "job", Path(tmp) / "cache"
            shutil.copytree(source, job)
            run = {}
            for stage in STAGES:
                if stage == "body":
                    change_body(case, job)
                if stage == "rebuild":
                    # Invalidate only the header bytes, with identical semantics.
                    with (job / "pre.tex").open("a") as f:
                        f.write("% reviewed again\n")
                item, observed = invoke(case, job, args, cache, variant, stage)
                if stage in ("initial", "unchanged") and observed["pdf"] != prior:
                    raise ValueError("initial PDF differs from the original")
                sha = item["oracle_sha256"]
                if fingerprints.setdefault(stage, sha) != sha:
                    raise ValueError(f"{variant} {stage}: differing diagnostics, links, files or PDF")
                run[stage] = item
                print(case["id"], i, variant, stage, round(item["total_s"], 3), flush=True)
            return run

    samples = paired_trials(("plain", "profile"), one, warmups=1, pairs=6)
    return dict(inputs_sha256=digest, samples=samples, summary=score(samples))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["timing", "survey", "edits"])
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--config-log", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--host-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tool", type=Path, default=TOOL)
    parser.add_argument("--probe")
    parser.add_argument("--final-only", action="store_true")
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    require_new_output(args.output, parser, "choose a new report path")
    if args.final_only and args.command != "timing":
        parser.error("--final-only applies to CLI timing only")
    args.timeout = 240
    args.format, args.engine = args.format.resolve(strict=True), bench.executable(args.engine)
    args.tool = args.tool.resolve(strict=True)
    switches("default")
    os.environ.update(bench.FIXED_ENV)
    keys = CASES if args.command == "survey" else list(PROFILES)
    if not set(args.case or []) <= set(keys):
        parser.error("select a reviewed case for this action")
    cases = bench.select(bench.catalog("full"), args.case or keys)
    report, refs = metadata(args, cases)
    report["tools"] = tool_digests(args.tool)
    report["pdf_policy"] = "last" if args.final_only else "every"
    if args.command == "timing":
        operation = timing
        report.update(warmups=1, pairs=6, order="AB/BA")
    else:
        if args.command == "edits":
            from phase7_edits import edits as operation
        else:
            from phase7_audit import survey as operation
        if not args.probe:
            parser.error("--probe is required for this action")
        args.probe = bench.executable(args.probe)
        report["probe_sha256"] = bench.digest(Path(args.probe))
    for key, case in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            report["cases"][key] = operation(case, args, Path(tmp), refs["cases"][key])
        write(args.output, report)
    report["complete"] = True
    write(args.output, report)


if __name__ == "__main__":
    main()
