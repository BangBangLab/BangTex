"""Check ordinary multi-pass PDF builds after cumulative edits and undo."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import shutil
import tempfile

from common import (bench, load_json, oracle, oracle_digest, require_new_output,
                    reset_bangtex_env, strip_oracle, validate_baseline, workflow,
                    write_json_atomic)
from phase6_history import history


CASES = ("edit-chapters", "bilingual-thesis", "indexed-handbook")


def build(case, work, args, engine, label):
    """Include tool output in the final state, and keep convergence probes separate."""
    passes = []
    pdf = (work / case["main"]).with_suffix(".pdf")

    def execute(argv, cwd, timeout, **kwargs):
        step = bench.execute(argv, cwd, timeout, **kwargs)
        if argv[0] == engine and cwd == work:
            passes.append(bench.digest(pdf))
        return step

    sample, output = workflow.recipe(case, work, args, engine, args.format, execute, label=label)
    if output != pdf or len(passes) != case["passes"]:
        raise ValueError("incomplete PDF recipe")
    fingerprint = bench.fingerprint(pdf, case)
    sidecars = {name: bench.digest(work / name) for name in oracle.file_state(work)}
    final = dict(pdf_sha256=bench.digest(pdf), pages=fingerprint["pages"],
                 oracle_sha256=oracle_digest(fingerprint), files=sidecars,
                 links_sha256=oracle_digest(oracle.links(pdf)))
    evidence = dict(passes_sha256=oracle_digest(passes),
                    rounds_sha256=oracle_digest(sample["rounds"]),
                    converged_at=sample["converged_at"])
    return final, evidence


def check_case(case, args, reference):
    result = dict(passes=case["passes"], tools=workflow.tools(case), stages={})
    label, mode = "prepare", "inputs"
    with tempfile.TemporaryDirectory(prefix="phase12-edits-") as tmp:
        root = Path(tmp)
        source = root / "original"
        source.mkdir()
        try:
            result["inputs_sha256"] = bench.prepare(case, source)
            if reference and result["inputs_sha256"] != reference["inputs_sha256"]:
                raise ValueError("unexpected fixture digest")
            inputs = root / "edited"
            engines = {"before": args.before, "candidate": args.engine}
            warm = {key: root / key for key in engines}
            for work in (inputs, *warm.values()):
                shutil.copytree(source, work)

            previous = None
            for label, recipe, updates, _ in history(case, source):
                mode = "edit"
                workflow.apply_replacements(source, (inputs, *warm.values()), updates)
                files = {p.relative_to(inputs).as_posix(): bench.digest(p)
                         for p in inputs.rglob("*") if p.is_file()}
                source_hash = oracle_digest(files)
                stage = dict(sources_sha256=source_hash, updated=sorted(updates))
                result["stages"][label] = stage
                observed = {}
                for key, engine in engines.items():
                    for kind in ("history", "clean"):
                        mode = f"{key}/{kind}"
                        work = warm[key] if kind == "history" else root / "clean"
                        if kind == "clean":
                            shutil.copytree(inputs, work)
                        if any(bench.digest(work / name) != digest for name, digest in files.items()):
                            raise ValueError("job inputs differ from the edited source tree")
                        observed[mode] = build(recipe, work, args, engine, label)
                        if kind == "clean":
                            shutil.rmtree(work)

                mode = "compare"
                final, warm_steps = observed["before/history"]
                clean_steps = observed["before/clean"][1]
                for name, (actual, steps) in observed.items():
                    if actual != final:
                        different = [k for k in final if actual[k] != final[k]]
                        stage["mismatch"] = {"baseline": final, name: actual}
                        raise ValueError(f"{name} differs from before/history in {different}")
                    expected = warm_steps if name.endswith("/history") else clean_steps
                    if steps != expected:
                        stage["mismatch"] = {"baseline": expected, name: steps}
                        raise ValueError(f"{name} pass evidence differs between engines")
                stage.update(final=final, history=warm_steps, clean=clean_steps)
                initial = result["stages"]["initial"]
                if label in ("initial", "unchanged", "undo"):
                    if source_hash != initial["sources_sha256"] or final != initial["final"]:
                        raise ValueError("original sources or outputs not restored")
                    if (reference and final["oracle_sha256"] !=
                            oracle_digest(strip_oracle(reference["oracle"]))):
                        raise ValueError("initial output differs from the full benchmark")
                elif (source_hash == previous["sources_sha256"] or
                      final["pdf_sha256"] == previous["final"]["pdf_sha256"]):
                    raise ValueError("edit did not change both input and PDF")
                previous = stage
                print(case["id"], label, final["pages"], "pages matched", flush=True)
        except (OSError, ValueError) as exc:
            result["failure"] = dict(stage=label, mode=mode, message=str(exc).replace(tmp, "<job>"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, help="matching local full PDF baseline")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    if args.jobs < 1:
        parser.error("jobs must be positive")
    args.before = bench.executable(args.before)
    args.engine = bench.executable(args.engine)
    args.format = args.format.resolve(strict=True)
    args.mode, args.timeout, args.check_convergence = "pdf", 240, True
    reset_bangtex_env({"BANGTEX_EQTB_COW": None}, fixed=True)
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    env = bench.environment(args.engine, args.format, cases)
    for key in ("engine_path", "format_path"):
        del env[key]
    driver = bench.digest(shutil.which("xdvipdfmx"))
    for engine in (args.before, args.engine):
        if bench.digest(Path(engine).with_name("xdvipdfmx")) != driver:
            parser.error("both engines must use the same xdvipdfmx as PATH")
    baseline = {}
    if args.baseline:
        data = load_json(args.baseline)
        validate_baseline(data, env, check_tools=True)
        baseline = data["cases"]
        if set(cases) - baseline.keys():
            parser.error("missing baseline cases")
    report = dict(environment=env, before_sha256=bench.digest(args.before),
                  baseline_sha256=bench.digest(args.baseline) if args.baseline else None,
                  driver_sha256=driver, cases={}, complete=False)
    with ProcessPoolExecutor(max_workers=min(len(cases), args.jobs)) as pool:
        tasks = {key: pool.submit(check_case, case, args, baseline.get(key))
                 for key, case in cases.items()}
        for key, task in tasks.items():
            report["cases"][key] = task.result()
            write_json_atomic(args.output, report)
    failed = [key for key, item in report["cases"].items() if "failure" in item]
    if failed:
        raise SystemExit(f"failed edit histories: {', '.join(failed)}")
    report["complete"] = True
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
