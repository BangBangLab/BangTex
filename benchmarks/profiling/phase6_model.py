"""Offline upper bounds. Never use timing or matching XDV as proof of safety."""

from collections import Counter
import hashlib
import os
from pathlib import Path
import statistics
import time

from common import cost_gate_passes


def landmark(rows, target):
    if not target:
        return None
    kind, value = target
    for i, event in enumerate(rows):
        if event["event"] != kind:
            continue
        if kind == "line" and event["line"] == value:
            return i
        if kind == "input" and Path(event["path"]).as_posix() == value:
            return i
    raise ValueError(f"missing trace landmark {target}")


def barriers(event, prefix, same_aux, same_xdv, same_dependencies):
    reasons = []
    if event["parameters"] or event["input_depth"] > 1:
        reasons.append("input-stack")
    if event["level"] != 1 or event["save_depth"] or event["condition"]:
        reasons.append("scope")
    if (event["nest"] or event["mode"] != 1 or event["page_contents"]
            or event["output_active"] or event["insertions"]):
        reasons.append("open-page")
    if event["streams"] or prefix["open"] or prefix["write"] or prefix["close"]:
        reasons.append("unreplayed-io")
    if prefix["read"] or prefix["pseudo"]:
        reasons.append("dynamic-input")
    if event["history"] or prefix["error"]:
        reasons.append("diagnostics")
    if not same_aux:
        reasons.append("aux-changed")
    if not same_xdv:
        reasons.append("xdv-prefix-changed")
    if not same_dependencies:
        reasons.append("external-inputs-changed")
    return reasons


def analyze(trace, prior, body, target):
    rows = trace["rows"]
    begin = landmark(rows, ("line", body))
    stop = landmark(rows, target)
    before = rows[begin]["ns"]
    counts = Counter(r["event"] for r in rows)
    result = {k: trace[k] for k in ("trace", "trace_sha256", "deps")}
    result.update(trace["end"], events=counts, preamble_ns=before - rows[0]["ns"],
                  body_ns=trace["end"]["end_ns"] - before, upper_ns=0, retained_ns=0,
                  deferred_writes=sum(r["event"] == "write" and r["shipping"] for r in rows),
                  aux_before_sha256=hashlib.sha256(
                      repr(sorted(trace["before"].items())).encode()).hexdigest())
    if not prior or stop is None or stop < begin:
        result["barriers"] = ["no-prior" if not prior else "no-body-prefix"]
        return result
    event = rows[stop]
    old = prior["rows"][landmark(prior["rows"], target)]
    data = trace["stream"][:event["xdv_bytes"]]
    same_stream = data == prior["stream"][:old["xdv_bytes"]]
    same_deps = trace["deps"]["sha256"] == prior["deps"]["sha256"]
    counts = Counter(r["event"] for r in rows[:stop])
    reasons = barriers(event, counts, trace["before"] == prior["before"], same_stream, same_deps)
    # Even a quiescent landmark would still need a proven interpreter,
    # font and output-stream restore protocol. Do not silently infer one.
    if not reasons:
        reasons.append("restore-unverified")
    result.update(upper_ns=event["ns"] - before, boundary=event, prefix_events=counts,
                  prefix_sha256=hashlib.sha256(data).hexdigest(), barriers=reasons)
    return result


def calibration(results, root):
    """Transfer real-size synthetic buffers, with a durable write, warm read and copy."""
    states = [p["boundary"] for r in results.values() for p in r["passes"] if "boundary" in p]
    size = max(e["table_bytes"] for e in states)
    xdv = max(e["xdv_bytes"] for e in states)
    block = bytearray(os.urandom(1 << 20)) * ((size >> 20) + 1)
    view = memoryview(block)[:size]
    dest = bytearray(size)
    records = []
    path = root / "calibration.tmp"
    prefix = root / "prefix.tmp"
    for _ in range(3):
        start = time.perf_counter()
        memoryview(dest)[:] = view
        copied = time.perf_counter()
        with path.open("wb") as stream:
            if stream.write(view) != size:
                raise OSError("short checkpoint write")
            stream.flush()
            os.fsync(stream.fileno())
        saved = time.perf_counter()
        with path.open("rb") as stream:
            if stream.readinto(dest) != size:
                raise OSError("short checkpoint read")
        loaded = time.perf_counter()
        with prefix.open("wb") as stream:
            if stream.write(view[:xdv]) != xdv:
                raise OSError("short XDV write")
        end = time.perf_counter()
        path.unlink()
        prefix.unlink()
        if dest != view:
            raise ValueError("copy calibration mismatch")
        records.append(dict(copy_s=copied-start, save_s=saved-copied,
                            load_s=loaded-saved, xdv_s=end-loaded))
    return dict(table_bytes=size, xdv_bytes=xdv, samples=records,
                median={k: statistics.median(r[k] for r in records) for k in records[0]})


def estimate(row, costs):
    """Charge one save, load, two copies and XDV replay per candidate pass."""
    total = row["summary"]["median_s"]
    upper = sum(p["upper_ns"] for p in row["passes"]) / 1e9
    retained = sum(p["retained_ns"] for p in row["passes"]) / 1e9
    k = costs["median"]
    transfer = replay = check = eligible_cost = 0
    for p in row["passes"]:
        if "boundary" not in p:
            continue
        e = p["boundary"]
        io = ((k["save_s"] + k["load_s"] + 2*k["copy_s"])
              * e["table_bytes"] / costs["table_bytes"])
        output = k["xdv_s"] * e["xdv_bytes"] / max(1, costs["xdv_bytes"])
        transfer += io
        replay += output
        check += p["deps"]["hash_s"]
        if p["retained_ns"]:
            eligible_cost += io + output + p["deps"]["hash_s"]
    hypothetical = upper - transfer - replay - check
    return dict(upper_s=upper, upper_pct=100*upper/total, transferable_s=retained,
                model_transfer_s=transfer, model_xdv_s=replay, model_dependency_s=check,
                hypothetical_net_s=hypothetical, hypothetical_net_pct=100*hypothetical/total,
                safe_net_s=max(0, retained-eligible_cost),
                action="evaluate" if retained > eligible_cost else "full")


def decision(cases):
    qualified = []
    for key, case in cases.items():
        row = case["edits"]["last"]
        if (cost_gate_passes(row["estimate"]["safe_net_s"],
                             row["summary"]["median_s"], row["summary"]["stdev_s"])
                and all(not p["barriers"] for p in row["passes"])):
            qualified.append(key)
    return dict(qualified=qualified, prototype=len(qualified) >= 2 and any(
        cases[k]["upstream"] for k in qualified))
