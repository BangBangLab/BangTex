"""Observe preambles in private, fixed-recipe jobs and check every XDV pass."""

from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from common import bench, oracle_digest, strip_oracle, workflow
from phase7 import final
from phase6_history import marker
from oracle import file_state, pass_record


SPANS = {"lookup", "font", "format", "reload"}
SENSITIVE = {"calendar", "timer", "random", "filetime", "special", "error", "open", "close"}


def analyze(rows, body):
    """Account for each interval once. Inclusive parent files overlap their children."""
    active = []
    exclusive, inclusive, events, sites = Counter(), Counter(), Counter(), Counter()
    start = previous = None
    for stamp, event, arg, depth, line, path in rows:
        if previous is not None and stamp < previous:
            raise ValueError("out-of-order trace")
        if active:
            exclusive[active[-1][1]] += stamp - previous
        previous = stamp
        if event in SPANS:
            if arg == 1:
                active.append((event, event, stamp))
            else:
                if not active or arg not in (-1, 0):
                    raise ValueError("unpaired operation")
                kind, name, began = active.pop()
                if kind != event:
                    raise ValueError("crossed operation spans")
                inclusive[name] += stamp - began
                if arg < 0:
                    events[event + "_failed"] += 1
        elif event == "input":
            if start is None:
                if active or depth != 1:
                    raise ValueError("invalid main input")
                start = stamp
                exclusive.clear()
            active.append(("input", Path(path).name, stamp))
        elif event == "leave":
            if not active:
                raise ValueError("unpaired input")
            kind, name, began = active.pop()
            if kind != "input":
                raise ValueError("input stack mismatch")
            inclusive[name] += stamp - began
        if start is None:
            continue
        if event == "line" and line == body:
            if len(active) != 1 or active[0][0] != "input" or sum(exclusive.values()) != stamp-start:
                raise ValueError("incomplete preamble accounting")
            return dict(preamble_ns=stamp-start, exclusive_ns=dict(exclusive), inclusive_ns=dict(inclusive),
                        events=dict(events), sites=dict(sites))
        if event not in SPANS or arg == 1:
            events[event + (f"_{arg}" if event == "write" else "")] += 1
        if event in SENSITIVE:
            sites[f"{active[-1][1]}:{line} {event} {arg}"] += 1
    raise ValueError("missing body landmark")


def trace_prefix(path, body, dest):
    rows = []
    with path.open("rb") as stream:
        for raw in stream:
            row = json.loads(raw)
            rows.append(row)
            if row[1] == "line" and row[4] == body:
                break
    summary = analyze(rows, body)
    packed = gzip.compress(json.dumps(rows, separators=(",", ":")).encode(), mtime=0)
    dest.write_bytes(packed)
    summary.update(body_line=body, trace=dest.name, sha256=hashlib.sha256(packed).hexdigest())
    return summary


def run(case, args, job, fmt, label, traces=None, *, pdf=False, convergence=False):
    engine = args.probe if traces is not None else args.engine
    doc = job / case["main"]
    passes, records, tools = [], [], []
    settings = type(args)(**{**vars(args), "mode": "pdf" if pdf else "split",
                             "check_convergence": convergence})

    def step(argv, cwd, limit, **kw):
        if cwd != job or argv[0] != engine:
            result = bench.execute(argv, cwd, limit, **kw)
            if cwd == job and argv[0] != "xdvipdfmx":
                tools.append(dict(after=len(passes), argv=argv, exit=result.code, files=file_state(job)))
            return result
        if traces is None:
            result = bench.execute(argv, cwd, limit, **kw)
        else:
            raw = job.parent / "current.trace"
            dest = traces / f"{case['id']}-{label}-{len(passes)+1}.json.gz"
            if dest.exists():
                raise ValueError(f"refusing to overwrite {dest}")
            raw.unlink(missing_ok=True)
            with patch.dict(os.environ, BT_PREAMBLE_TRACE=str(raw)):
                result = bench.execute(argv, cwd, limit, **kw)
            body = marker(doc.read_text(), r"\begin{document}") + 1
            records.append(trace_prefix(raw, body, dest))
        record = pass_record(job, result.output, result.code, {})
        if not pdf:
            record["xdv"] = bench.digest(doc.with_suffix(".xdv"))
        passes.append(record)
        return result

    sample, _ = workflow.recipe(case, job, settings, engine, fmt, step, label=label)
    return dict(passes=passes, tools=tools, convergence=sample.get("converged_at"),
                final=final(job, case)), records, sample["tex_s"]


def survey(case, args, root, reference):
    traces = args.output.parent / "traces"
    traces.mkdir(exist_ok=True)
    control, probe = root / "control", root / "probe"
    control.mkdir()
    digest = bench.prepare(case, control)
    if digest != reference["inputs_sha256"]:
        raise ValueError("unexpected source")
    shutil.copytree(control, probe)
    report = dict(inputs_sha256=digest, states={})
    expected = strip_oracle(reference["oracle"])
    for label in ("initial", "unchanged"):
        normal, _, full = run(case, args, control, args.format, label)
        actual, records, timed = run(case, args, probe, args.format, label, traces)
        if actual != normal or normal["final"]["pdf"] != expected or len(records) != case["passes"]:
            raise ValueError(f"{case['id']} {label}: different probe, inputs or outputs")
        report["states"][label] = dict(passes=records, control_s=full, probe_s=timed,
                                      oracle_sha256=oracle_digest(actual),
                                      xdv=[p["xdv"] for p in actual["passes"]],
                                      diagnostics=[p["diagnostics"] for p in actual["passes"]])
        print(case["id"], label, sum(p["preamble_ns"] for p in records)/1e9, flush=True)
    return report
