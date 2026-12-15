"""Run the Phase 1 control, split workflow and dependency probe in fresh jobs."""

import argparse
from pathlib import Path
import shutil
import statistics
import tempfile
import time

from common import (BASELINE_FIELDS, bench, load_json, materialize, oracle_digest,
                    paired_trials, validate_baseline, workflow, write_json_atomic)


SURVEY = """startup-page macro-expansion paragraph-breaks mixed-bidi cjk-paragraphs graphite-shaping
math-layout xdv-images font-metrics ams-guide ieee-paper chess-lecture
paragraph-feedback box-feedback thu-dissertation section-bibliographies beamer-conference
bilingual-thesis indexed-handbook two-column-paper polyglot-math overlay-plots image-atlas
long-paragraphs font-switches many-inputs many-pages homework-cn""".split()

PAIRED = ["startup-page", "ams-guide", "thu-dissertation", "indexed-handbook", "polyglot-math"]


def run(case, args, engine, fmt, mode, trace_dir=None, collect=None):
    """Use the normal recipe, including tool order, round assertions and PDF checks."""
    steps, xdv = [], []
    stem = Path(case["main"]).stem

    def timed(argv, cwd, timeout, **kwargs):
        role = "engine" if argv[0] == engine else argv[0]
        result = bench.execute(argv, cwd, timeout, **kwargs)
        steps.append(dict(role=role, wall_s=result.seconds, cpu_s=result.user + result.system,
                          peak_kib=result.peak_kib))
        if role == "engine" and mode == "split":
            xdv.append(bench.digest(cwd / (stem + ".xdv")))
            if trace_dir:
                shutil.move(cwd / ".evidence/phase1.trace", trace_dir / f"{len(xdv)}.trace")
        return result

    with tempfile.TemporaryDirectory(prefix="bangtex-survey-") as temp:
        job = Path(temp)
        inputs = bench.prepare(case, job)
        settings = argparse.Namespace(mode=mode, timeout=args.timeout)
        sample, pdf = workflow.recipe(case, job, settings, engine, fmt, timed)
        observed = workflow.observe(case, sample, pdf)
        result = dict(steps=steps, total_s=sample["total_s"], xdv=xdv)
        if collect:
            result.update(collect(job))
        return result, inputs, observed


def survey(case, args, engine, fmt, ref):
    directory = args.work / case["id"]
    directory.mkdir()
    control, inputs, observed = run(case, args, engine, fmt, "split")
    if inputs != ref["inputs_sha256"] or ("oracle" in ref and observed != ref["oracle"]):
        raise ValueError(f"{case['id']} control differs from baseline: "
                         f"{bench.differences(ref['oracle'], observed) if 'oracle' in ref else 'inputs'}")
    if "oracle" not in ref:
        # Phase 0 stores stress input hashes and page counts only.
        _, sha, checked = run(case, args, engine, fmt, "pdf")
        if inputs != sha or observed != checked or ref["pages"] != observed["pages"]:
            raise ValueError(f"{case['id']} split and piped PDF differ")
    probe, sha, checked = run(case, args, args.probe, fmt, "split", directory)
    if sha != inputs or probe["xdv"] != control["xdv"] or checked != observed:
        raise ValueError(f"{case['id']} probe mismatch: {bench.differences(observed, checked)}")
    return dict(inputs_sha256=inputs, oracle_sha256=oracle_digest(observed), pages=observed["pages"],
                control=control, probe=probe, oracle_matched=True)


def paired(case, args, engine, fmt, ref, plain):
    def one(label, _):
        sample, sha, observed = run(case, args, engine, fmt if label == "gzip" else plain, "pdf")
        if sha != ref["inputs_sha256"] or observed != ref["oracle"]:
            raise ValueError(f"{case['id']} {label}: {bench.differences(ref['oracle'], observed)}")
        return sample["total_s"]

    results = paired_trials(("gzip", "plain"), one, warmups=0, pairs=args.pairs)
    return dict(samples_s=results, oracle_matched=True, inputs_sha256=ref["inputs_sha256"],
                medians_s={k: statistics.median(v) for k, v in results.items()})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["survey", "paired"])
    p.add_argument("--engine", required=True)
    p.add_argument("--probe")
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--work", required=True, type=Path)
    p.add_argument("--baseline", type=Path, default=bench.ROOT / "baselines/phase0-linux.json")
    p.add_argument("--case", action="append")
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--pairs", type=int, default=4)
    args = p.parse_args()
    base = load_json(args.baseline)
    engine, fmt = bench.executable(args.engine), args.format.resolve(strict=True)
    if args.timeout < 1 or args.pairs < 2 or args.pairs % 2:
        p.error("use a positive timeout and an even number of pairs >= 2")
    if args.action == "survey" and not args.probe:
        p.error("survey requires --probe")
    catalog = {**bench.catalog("full"), **bench.catalog("stress")}
    cases = bench.select(catalog, args.case or (SURVEY if args.action == "survey" else PAIRED))
    env = bench.environment(engine, fmt, cases)
    try:
        validate_baseline(base, env, fields=("engine_sha256", *BASELINE_FIELDS))
    except ValueError as exc:
        p.error(str(exc))
    args.work.mkdir(parents=True)
    report = dict(environment=env, baseline_sha256=bench.digest(args.baseline), cases={})
    refs = dict(base["cases"])
    if args.action == "survey":
        args.probe = bench.executable(args.probe)
        report["probe_sha256"] = bench.digest(Path(args.probe))
        stress = load_json(bench.ROOT / "baselines/phase0-controls.json")["stress"]
        refs.update(stress["cases"])
    else:
        start = time.monotonic()
        plain = materialize(fmt, args.work / "plain")
        report.update(plain_sha256=bench.digest(plain), plain_bytes=plain.stat().st_size,
                      gzip_bytes=fmt.stat().st_size, prepare_s=time.monotonic() - start,
                      order="alternating AB/BA, gzip first, prepared once outside measurements")
    for key, case in cases.items():
        if key not in refs or case.get("edits"):
            p.error(f"{key} requires a fixed, successful workflow with reference inputs")
        if args.action == "survey":
            result = survey(case, args, engine, fmt, refs[key])
        else:
            result = paired(case, args, engine, fmt, refs[key], plain)
        report["cases"][key] = result
        print(key, result.get("medians_s", "matched"), flush=True)
    write_json_atomic(args.work / "report.json", report)


if __name__ == "__main__":
    main()
