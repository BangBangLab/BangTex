"""Measure full edit histories. The probe never skips or restores a TeX action."""

import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import patch

from common import (bench, metrics, oracle_digest, parse_fls, strip_oracle, workflow,
                    write_json_atomic as write)
from phase5 import metadata, switches
from phase6_history import CASES, history, marker
from oracle import file_state, links, pass_record


FIELDS = ("ns event arg depth line pages xdv_bytes last_bop input_depth parameters level group "
          "save_depth condition nest mode page_contents output_active insertions fonts streams "
          "shipping history table_bytes path").split()


def decode(raw):
    records = [json.loads(row) for row in raw.splitlines()]
    end = records.pop()
    rows = [dict(zip(FIELDS, row, strict=True)) for row in records]
    if (not rows or rows[0]["event"] != "input" or rows[-1]["event"] != "finish"
            or not 0 < end["format_ns"] <= rows[0]["ns"] <= rows[-1]["ns"] <= end["end_ns"]
            or any(a["ns"] > b["ns"] for a, b in zip(rows, rows[1:]))):
        raise ValueError("incomplete or unordered interpreter trace")
    return rows, end


def dependencies(fls, job, fmt, aliases):
    _, paths = parse_fls(fls, job, exclude=(fmt,))
    if not paths:
        raise ValueError("empty recorder input set")
    # Local source edits are tracked separately by history(). Aliases are
    # assets replaced in place, including graphics only the driver can see.
    start = time.perf_counter()
    hashes = {str(p): bench.digest(p) for p in sorted(paths)}
    for name in aliases:
        hashes[name] = bench.digest(job / name)
    elapsed = time.perf_counter() - start
    volume = sum(p.stat().st_size for p in paths) + sum((job / p).stat().st_size for p in aliases)
    return dict(sha256=oracle_digest(hashes), count=len(hashes), bytes=volume, hash_s=elapsed)


def capture(job, case, args, label, engine, trace_dir=None, split=True, convergence=True):
    """Keep extra convergence runs in their clone out of both timings and trace counts."""
    run_args = type(args)(**{**vars(args), "mode": "split" if split else "pdf",
                            "check_convergence": convergence})
    document = job / case["main"]
    passes, traces = [], []

    def step(argv, cwd, timeout, **kw):
        if argv[0] != engine or cwd != job:
            return bench.execute(argv, cwd, timeout, **kw)
        if trace_dir:
            path = trace_dir / f"{label}-{len(passes)+1}.jsonl"
            before = file_state(cwd)
            with patch.dict(os.environ, BT_EDIT_TRACE=str(path), BANGTEX_PREAMBLE_RECORD="1"):
                proc = bench.execute([*argv[:-1], "-recorder", argv[-1]], cwd, timeout, **kw)
        else:
            proc = bench.execute(argv, cwd, timeout, **kw)
        if split:
            xdv = document.with_suffix(".xdv")
            passes.append(dict(xdv=bench.digest(xdv),
                               **pass_record(cwd, proc.output, proc.code, {})))
        if trace_dir:
            raw = path.read_bytes()
            rows, end = decode(raw)
            packed = path.with_suffix(".jsonl.gz")
            packed.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
            path.unlink()
            stream = xdv.read_bytes()
            if (sum(r["event"] == "ship_out" for r in rows) != rows[-1]["pages"]
                    or rows[-1]["xdv_bytes"] > len(stream)):
                raise ValueError("shipout count or XDV position inconsistent")
            traces.append(dict(rows=rows, end=end, before=before, stream=stream,
                               trace=packed.name, trace_sha256=bench.digest(packed),
                               deps=dependencies(document.with_suffix(".fls"), job, args.format,
                                                 case.get("aliases", {}))))
        return proc

    sample, pdf = workflow.recipe(case, job, run_args, engine, args.format, step, label=label)
    final = dict(pdf=bench.fingerprint(pdf, case), links=links(pdf), files=file_state(job))
    record = dict(final=final, passes=passes, convergence=sample.get("converged_at"))
    sample.pop("rounds", None)
    sample["cpu_s"] = sample.pop("cpu_user_s") + sample.pop("cpu_system_s")
    return record, sample, traces


def run_case(case, args, root, baseline):
    from phase6_model import analyze, calibration, estimate
    source = root / "source"
    source.mkdir()
    digest = bench.prepare(case, source)
    if digest != baseline["inputs_sha256"]:
        raise ValueError("original input differs from the reference")
    out = args.traces / case["id"]
    out.mkdir()
    clean_source, control, probe = [root / d for d in ("inputs", "control", "probe")]
    repeats = [root / f"pdf-{n}" for n in range(7)]
    jobs = [clean_source, control, probe, *repeats]
    for job in jobs:
        shutil.copytree(source, job)
    previous, results, sources = [], {}, {}
    for label, recipe, updates, target in history(case, source):
        for name, text in updates.items():
            sources[name] = hashlib.sha256(text.encode()).hexdigest()
            for job in jobs:
                (job / name).write_text(text)
        body = marker((probe / case["main"]).read_text(), r"\begin{document}") + 1
        expect, split, _ = capture(control, recipe, args, label, args.engine)
        actual, instrumented, traces = capture(probe, recipe, args, label, args.probe, out)
        if expect != actual or len(traces) != case["passes"]:
            raise ValueError(f"{label}: split control and probe differ in "
                             f"{[k for k in expect if expect[k] != actual[k]]}")
        clean = root / ("clean-" + label)
        shutil.copytree(clean_source, clean)
        rebuilt, _, _ = capture(clean, recipe, args, label, args.engine, split=False)
        if expect["final"] != rebuilt["final"]:
            diff = bench.differences(expect["final"]["pdf"], rebuilt["final"]["pdf"])
            raise ValueError(f"{label}: history vs clean rebuild {diff} "
                             f"{[k for k in expect['final'] if expect['final'][k] != rebuilt['final'][k]]}")
        if label in ("initial", "undo", "unchanged"):
            if expect["final"]["pdf"] != strip_oracle(baseline["oracle"]):
                raise ValueError(f"{label}: original output changed")
        passes = [analyze(t, previous[n] if previous else None, body, target)
                  for n, t in enumerate(traces)]
        previous = traces
        samples = []
        for i, directory in enumerate(repeats):
            result, perf, _ = capture(directory, recipe, args, label, args.engine,
                                      split=False, convergence=False)
            if result["final"] != expect["final"]:
                raise ValueError(f"{label} repeat {i}: ordinary PDF differs")
            if i:
                samples.append(perf)
        results[label] = dict(target=target, body_line=body, changed_files=dict(sources),
                              pages=expect["final"]["pdf"]["pages"], converged_at=expect["convergence"],
                              history_sha256=oracle_digest(expect), final_sha256=oracle_digest(expect["final"]),
                              xdv=[p["xdv"] for p in expect["passes"]], split=split,
                              instrumented=instrumented, passes=passes,
                              samples=samples, summary=metrics(samples))
        write(out / (label + ".json"), results[label])
        print(case["id"], label, results[label]["summary"]["median_s"], flush=True)
    costs = calibration(results, root)
    for row in results.values():
        row["estimate"] = estimate(row, costs)
    return dict(inputs_sha256=digest, calibration=costs, edits=results,
                upstream="source_dir" in case)


def edits(args):
    switches("default")
    args.probe = bench.executable(args.probe)
    if not set(args.case or []) <= set(CASES):
        raise ValueError("select a reviewed edit history")
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    report, baseline = metadata(args, cases)
    report.update(probe_sha256=bench.digest(Path(args.probe)), warmups=1, repeats=6,
                  trace_fields=FIELDS)
    args.traces = args.traces.resolve()
    args.traces.mkdir(parents=True)
    for key, case in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            report["cases"][key] = run_case(case, args, Path(tmp), baseline["cases"][key])
        write(args.output, report)
    return report
