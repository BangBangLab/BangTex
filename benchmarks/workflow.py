"""Ordered TeX/tool invocations, per-pass evidence, and same-directory recovery."""

import json
from pathlib import Path
import shutil
import tempfile

from execution import Failure, driver_cmd, xelatex_cmd
from oracle import EVIDENCE_EXTS, OracleError, file_state, fingerprint, pass_record


def tools(case):
    tasks = case.get("tools", [])
    if "bibtex_after_pass" in case:
        tasks = [*tasks, {"after": case["bibtex_after_pass"], "name": "bibtex"}]
    return tasks


def tool_args(name, stem):
    return {"bibtex": [stem], "biber": [stem],
            "makeindex": [stem + ".idx"]}[name]


def blank_sample():
    return dict(tex_s=[], driver_s=[], bibtex_s=[], cpu_user_s=0.0, cpu_system_s=0.0,
                peak_kib=0, total_s=0.0)


def convergence(history, state):
    if history and state == history[-1]:
        return True
    if state in history:
        raise Failure("oscillation", f"auxiliary files cycle after pass {len(history)+1}"
                      f" back to pass {history.index(state)+1}")
    history.append(state)
    return False


def recipe(case, work, args, engine, fmt, execute, *, label=None):
    """Check each declared step before the next pass can overwrite its evidence."""
    sample = blank_sample()
    records = []
    stem = Path(case["main"]).stem
    split = args.mode == "split"
    enhanced = case.get("suite") in ("regression", "complex", "stress")
    tex = xelatex_cmd(engine, case["main"], fmt, no_pdf=split)
    evidence = work / ".evidence"
    evidence.mkdir(exist_ok=True)
    check = getattr(args, "check_convergence", False) and case["passes"] > 1
    if check and case["passes"] > 8:
        raise ValueError("convergence checks support at most eight passes")
    history = []
    if label:
        evidence = evidence / label
        evidence.mkdir(exist_ok=True)

    def step(name, argv, expected=0, timeout=None):
        limit = timeout or args.timeout
        with (evidence / "commands.jsonl").open("a") as log:
            print(json.dumps(dict(pass_no=n, argv=argv, expected=expected, timeout=limit)), file=log)
        try:
            if expected:
                result = execute(argv, work, limit, expected=expected)
            else:
                result = execute(argv, work, limit)
        except Failure as exc:
            raise Failure(exc.category, f"pass {n} {name}: {exc}") from exc
        sample["cpu_user_s"] += result.user
        sample["cpu_system_s"] += result.system
        sample["peak_kib"] = max(sample["peak_kib"], result.peak_kib)
        sample.setdefault(name + "_s", []).append(result.seconds)
        sample["total_s"] += result.seconds
        return result

    for n in range(1, case["passes"] + 1):
        expected = case.get("rounds", {}).get(str(n), {})
        result = step("tex", tex, expected.get("exit", 0))
        if split and not result.code:
            step("driver", driver_cmd(stem))
        if enhanced:
            (evidence / f"pass-{n}.txt").write_text(result.output)
            for ext in EVIDENCE_EXTS:
                path = work / (stem + ext)
                if path.is_file():
                    shutil.copyfile(path, evidence / f"pass-{n}{ext}.txt")
            try:
                records.append(pass_record(work, result.output, result.code, expected))
            except OracleError as exc:
                raise OracleError(f"pass {n}: {exc}") from exc
        if result.code:
            if n != case["passes"]:
                raise OracleError(f"pass {n}: failing pass must end the recipe")
            break
        for task_index, task in enumerate(tools(case), 1):
            if task["after"] == n:
                tool = task["name"]
                args_for_tool = tool_args(tool, task.get("stem", stem))
                for path in task.get("inputs", []):
                    if not (work / path).is_file():
                        raise OracleError(f"pass {n}: missing {tool} input {path}")
                run = step(tool, [tool, *args_for_tool], timeout=task.get("timeout"))
                (evidence / f"pass-{n}-{tool}-{task_index}.txt").write_text(run.output)
                for path in task.get("outputs", []):
                    if not (work / path).is_file():
                        raise OracleError(f"pass {n}: missing {tool} output {path}")
                    shutil.copyfile(work / path, evidence / f"pass-{n}-{Path(path).name}.txt")
        if check:
            current = file_state(work)
            if not history or history[-1] != current:
                convergence(history, current)
            else:
                history.append(current)
    if records:
        sample["rounds"] = records
    if check and not result.code:
        # The convergence experiment must not alter the fixed-pass PDF or its timing.
        with tempfile.TemporaryDirectory(prefix="converge-") as tmp:
            clone = Path(tmp) / "job"
            shutil.copytree(work, clone)
            count = len(history)
            stable = len(history) > 1 and history[-1] == history[-2]
            while not stable and count < 8:
                count += 1
                extra = execute(tex, clone, args.timeout)
                (evidence / f"convergence-{count}.txt").write_text(extra.output)
                stable = convergence(history, file_state(clone))
            if not stable:
                raise Failure("nonconvergence", "auxiliary files still changing after eight passes")
            sample["converged_at"] = count
    if result.code:
        return sample, None
    return sample, work / (stem + ".pdf")


def observe(case, sample, pdf):
    if pdf is None:
        observed = {"schema": 1, "pages": 0, "raster_dpi": None, "page_fingerprints": [],
                    "sidecars": sample["rounds"][-1]["files"]}
    else:
        observed = fingerprint(pdf, case)
    if "rounds" in sample:
        observed["rounds"] = sample.pop("rounds")
    return observed


def apply_replacements(source, directories, replacements):
    """Apply edit replacements (str, copy-from dict, or None revert) across directories."""
    for name, value in replacements.items():
        for directory in directories:
            target = directory / name
            if value is None:
                shutil.copyfile(source / name, target)
            elif isinstance(value, dict):
                shutil.copyfile(source / value["from"], target)
            else:
                target.write_text(value)


def edited(case, source, work, args, engine, fmt, execute, observed):
    """Compare warm editing and recovery against rebuilds from source-only copies."""
    clean_inputs = work.parent / "edited-inputs"
    shutil.copytree(source, clean_inputs)
    results = []
    clean_case = {k: v for k, v in case.items() if k not in ("rounds", "edits")}
    clean_case.update(case.get("repaired", {}))
    for index, edit in enumerate(case["edits"], 1):
        apply_replacements(source, (work, clean_inputs), edit["replace"])
        clean = work.parent / f"clean-{index}"
        shutil.copytree(clean_inputs, clean)
        outputs = []
        for job in (work, clean):
            sample, pdf = recipe(clean_case, job, args, engine, fmt, execute,
                                 label=f"edit-{index}")
            current = fingerprint(pdf, clean_case)
            current["files"] = file_state(job)
            outputs.append(current)
            if job == work:
                elapsed = sample["total_s"]
                edit_peak = sample["peak_kib"]
        if outputs[0] != outputs[1]:
            changed = [key for key in outputs[0] if outputs[0][key] != outputs[1][key]]
            raise OracleError(f"edit {index} {edit['name']}: clean build differs in {changed}")
        results.append({"name": edit["name"], "total_s": elapsed, "peak_kib": edit_peak,
                        "clean_s": sample["total_s"], "clean_peak_kib": sample["peak_kib"]})
        observed.setdefault("edits", []).append(outputs[0])
        shutil.rmtree(clean)
    shutil.rmtree(clean_inputs)
    return results
