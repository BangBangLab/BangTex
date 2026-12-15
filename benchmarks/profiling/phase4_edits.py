"""Compare precompiled and normal edit histories, plus clean independent rebuilds."""

import argparse
from pathlib import Path
import shutil
import tempfile
import time

from common import (bench, load_json, oracle_digest, require_new_output, reset_bangtex_env,
                    validate_baseline, workflow, write_json_atomic)
from phase4_workflow import measure, organize
from bangtex_preamble import materialize
from oracle import file_state, pass_record


CASES = ["edit-chapters", "edit-font", "edit-image", "polyglot-math", "bibtex-citations"]


def stages(case, source):
    yield "initial", {}, False
    if not any(e["name"] == "unchanged" for e in case.get("edits", [])):
        yield "unchanged", {}, True
    for edit in case.get("edits", []):
        yield edit["name"], edit["replace"], True
    if case["id"] == "polyglot-math":
        # Keep the first version byte-identical to the benchmark. Then
        # exercise a visible change to a command defined by the preamble.
        body = (source / "main.tex").read_text()
        header = (source / "pre.tex").read_text()
        yield "body", {"main.tex": body.replace("Mixed scripts", "Revised scripts")}, True
        new_body = body.replace("Mixed scripts", r"\revisedtitle")
        yield "preamble", {"main.tex": new_body,
                           "pre.tex": header + "\\newcommand{\\revisedtitle}{Edition A}\n"}, False
        yield "preamble-only", {"pre.tex": header + "\\newcommand{\\revisedtitle}{Edition B}\n"}, False
        yield "undo", {"main.tex": None, "pre.tex": None}, True


def run(case, work, args, fmt, stage):
    events = []

    def step(argv, cwd, timeout, **kwargs):
        result = bench.execute(argv, cwd, timeout, **kwargs)
        if argv[0] == args.engine:
            xdv = (cwd / case["main"]).with_suffix(".xdv")
            events.append(dict(xdv=bench.digest(xdv),
                               **pass_record(cwd, result.output, result.code, {})))
        return result

    sample, pdf = workflow.recipe(case, work, args, args.engine, fmt, step, label=stage)
    final = dict(pdf=bench.fingerprint(pdf, case), files=file_state(work))
    return dict(final=final, passes=events, convergence=sample.get("converged_at"))


def check(case, args, root, reference):
    source = root / "source"
    source.mkdir()
    if organize(case, source) != reference["inputs_sha256"]:
        raise ValueError("unexpected input")
    clean_inputs, normal, cached = [root / n for n in ("inputs", "normal", "cached")]
    jobs = (clean_inputs, normal, cached, root / "last_plain", root / "preamble")
    for directory in jobs:
        shutil.copytree(source, directory)
    cache = root / "formats"
    results = []
    for label, replacements, expect_hit in stages(case, source):
        workflow.apply_replacements(source, jobs, replacements)
        start = time.perf_counter()
        fmt, hit = materialize(args.engine, args.format, cached / case["main"], cached / "pre.json", cache)
        seconds = time.perf_counter() - start
        if hit != expect_hit:
            raise ValueError(f"{case['id']} {label}: unexpected hit={hit}")
        expected = run(case, normal, args, args.format, label)
        actual = run(case, cached, args, fmt, label)
        if actual != expected:
            raise ValueError(f"{case['id']} {label}: different warm history {actual['passes']} "
                             f"vs {expected['passes']}")
        clean = root / ("clean-" + label)
        shutil.copytree(clean_inputs, clean)
        if run(case, clean, args, args.format, label)["final"] != actual["final"]:
            raise ValueError(f"{case['id']} {label}: clean output differs")
        cli = {}
        for mode in ("last_plain", "preamble"):
            sample, observed = measure(case, root / mode, args, mode, root / (mode + "-cache"))
            if observed != oracle_digest(actual["final"]["pdf"]):
                raise ValueError(f"{case['id']} {label}: {mode} output differs")
            if mode == "preamble" and sample["cache"] != ("hit" if expect_hit else "built"):
                raise ValueError(f"{case['id']} {label}: unexpected CLI cache state")
            cli[mode] = sample
        results.append(dict(edit=label, hit=hit, prepare_s=seconds, bytes=fmt.stat().st_size,
                            cli=cli,
                            history_sha256=oracle_digest(actual), final_sha256=oracle_digest(actual["final"]),
                            xdv=[p["xdv"] for p in actual["passes"]], converged_at=actual["convergence"]))
        print(case["id"], label, "hit" if hit else "build", "matched", flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=CASES, action="append")
    args = parser.parse_args()
    require_new_output(args.output, parser)
    args.engine = bench.executable(args.engine)
    args.format = args.format.resolve(strict=True)
    args.mode, args.timeout, args.check_convergence = "split", 240, True
    reset_bangtex_env({"BANGTEX_FMT_PREFETCH": "0"}, fixed=True)
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    baseline = load_json(args.baseline)
    env = bench.environment(args.engine, args.format, cases)
    try:
        validate_baseline(baseline, env)
    except ValueError as exc:
        parser.error(str(exc))
    report = dict(environment=env, baseline_sha256=bench.digest(args.baseline), cases={})
    for key, case in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            report["cases"][key] = check(case, args, Path(tmp), baseline["cases"][key])
        write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
