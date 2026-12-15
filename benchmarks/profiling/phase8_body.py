"""Validate fork and private file replay against the five Phase 6 last-chapter edits."""

import argparse
import os
from pathlib import Path
import shutil
import tempfile
import time
from unittest.mock import patch

from common import (bench, cost_gate_passes, load_json as load, oracle_digest,
                    require_new_output, write_json_atomic as write)
from phase5 import metadata, switches
from phase6 import capture
from phase6_history import CASES, history
from phase8_checkpoint import experiment, TERMINAL
from execution import Step
from oracle import file_state


def estimate(row, fixed):
    """Credit only the previously measured body interval, never start-up."""
    passes = row["passes"]
    if len(passes) != len(fixed["passes"]):
        raise ValueError("missing pass")
    gross = cost = 0
    for p, ref in zip(passes, fixed["passes"], strict=True):
        if p["action"] == "full":
            if not p["reasons"]:
                raise ValueError("unexplained fallback")
            continue
        if (p["action"] != "checked" or p["output_sha256"] != p["expected_sha256"]
                or set(p["verified"]) != {"log", "events", "recorder", "terminal"}
                or set(p["costs_ns"]) != {"flush", "capture", "hash", "fork", "recheck", "replay", "seek"}
                or any(not isinstance(n, int) or n < 0 for n in p["costs_ns"].values())):
            raise ValueError("incomplete checkpoint check")
        gross += ref["upper_ns"]
        cost += sum(p["costs_ns"].values())
    net = (gross - cost) / 1e9
    ref_s = fixed["summary"]["median_s"]
    stdev = fixed["summary"]["stdev_s"]
    return dict(credited_s=gross/1e9, overhead_s=cost/1e9, estimated_s=net,
                estimated_pct=100*net/ref_s, reference_s=ref_s, stdev_s=stdev,
                clears_cost_gate=cost_gate_passes(net, ref_s, stdev))


def check(case, args, root, reference, saved):
    source = root / "source"
    source.mkdir()
    digest = bench.prepare(case, source)
    if digest != reference["inputs_sha256"] or digest != saved["inputs_sha256"]:
        raise ValueError("fixture changed")
    control, restored = root / "control", root / "restored"
    shutil.copytree(source, control)
    prior, starts, passes = {}, [], []
    real = bench.execute
    for label, recipe, updates, target in history(case, source):
        if label == "last":
            if len(updates) != 1:
                raise ValueError("expected one edit")
            path, edited = next(iter(updates.items()))
            previous = (control / path).read_bytes()
            line = target[1] if target[0] == "line" else 1
        for name, content in updates.items():
            (control / name).write_text(content)
        if label == "last":
            shutil.copytree(control, restored)

        def record(argv, cwd, timeout, **kw):
            if label == "first" and cwd == control and argv[0] == args.engine:
                starts.append(file_state(cwd))
            return real(argv, cwd, timeout, **kw)

        with patch.object(bench, "execute", record):
            normal, _, _ = capture(control, recipe, args, label, args.engine)
        fixed = saved["edits"][label]
        if oracle_digest(normal) != fixed["history_sha256"]:
            raise ValueError(f"{case['id']} {label}: input, output or convergence mismatch")
        if label == "first":
            prior = normal
        if label == "last":
            break
    else:
        raise ValueError("missing last edit")

    def step(argv, cwd, timeout, **kw):
        # Keep every original driver, external tool and convergence check.
        if cwd != restored or argv[0] != args.engine:
            return real(argv, cwd, timeout, **kw)
        n = len(passes)
        boundary = fixed["passes"][n]
        reasons = []
        if starts[n] != file_state(restored):
            reasons.append("aux-changed")
        if "xdv-prefix-changed" in boundary["barriers"]:
            reasons.append("xdv-prefix-changed")
        if "external-inputs-changed" in boundary["barriers"]:
            reasons.append("external-inputs-changed")
        if reasons:
            passes.append(dict(action="full", reasons=reasons))
            return real(argv, cwd, timeout, **kw)
        # Only the recorded, hash-locked final edit is eligible here.
        start = time.perf_counter()
        (cwd / path).write_bytes(previous)
        result = experiment(args.probe, argv, cwd, path, line, edited.encode(),
                            timeout, prior["passes"][n])
        passes.append(dict(action="checked", expected_sha256=oracle_digest(normal["passes"][n]), **result))
        text = (cwd / TERMINAL).read_text(errors="replace")
        return Step(time.perf_counter()-start, 0, 0, 0, 0, text)

    with patch.object(bench, "execute", step):
        actual, _, _ = capture(restored, recipe, args, "last", args.engine)
    if actual != normal or len(starts) != case["passes"]:
        raise ValueError("changed XDV, tools, diagnostics, convergence, sidecars or PDF")
    row = dict(inputs_sha256=digest, target=path, line=line, upstream=saved["upstream"],
               history_sha256=oracle_digest(actual), xdv=fixed["xdv"], passes=passes)
    row["estimate"] = estimate(row, fixed)
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", required=True)
    p.add_argument("--probe", required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--host-id", required=True)
    p.add_argument("--config-log", type=Path, required=True)
    p.add_argument("--histories", type=Path, default=Path(__file__).with_name("phase6-data"))
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--case", action="append", choices=CASES)
    args = p.parse_args()
    require_new_output(args.output, p, "use a new output")
    args.engine, args.probe = bench.executable(args.engine), bench.executable(args.probe)
    args.format = args.format.resolve(strict=True)
    args.timeout, args.command = 240, "phase8-body"
    switches("default")
    os.environ.update(bench.FIXED_ENV)
    cases = bench.select(bench.catalog("full"), args.case or CASES)
    report, ref = metadata(args, cases)
    report.update(probe_sha256=bench.digest(Path(args.probe)), histories={})
    for key, case in cases.items():
        data = args.histories / (key + ".json")
        previous = load(data)
        if (not previous["complete"] or previous["command"] != "edits"
                or any(report[k] != previous[k] for k in ("host", "baseline_sha256", "driver_sha256"))
                or any(report["environment"][k] != previous["environment"][k] for k in
                       ("platform", "cpu", "font_inventory_sha256", "engine_sha256", "format_sha256"))):
            raise ValueError("use Phase 6 reference histories for the same machine and build")
        report["histories"][key] = bench.digest(data)
        with tempfile.TemporaryDirectory() as tmp:
            row = check(case, args, Path(tmp), ref["cases"][key], previous["cases"][key])
        report["cases"][key] = row
        print(key, [p["action"] for p in row["passes"]], row["estimate"], flush=True)
        write(args.output, report)
    report["complete"] = True
    write(args.output, report)


if __name__ == "__main__":
    main()
