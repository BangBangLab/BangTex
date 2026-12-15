"""Replay measured synchronous work on a serial producer and N hypothetical workers."""

import argparse
from collections import Counter
import heapq
from pathlib import Path
from statistics import median
from typing import NamedTuple

from common import bench, load_json, require_new_output, write_json_atomic


WORKERS = (2, 4, 8)
REASONS = {1: "dimensions", 2: "glyphs", 3: "copy", 4: "release", 5: "remeasure",
           6: "exit", 7: "picture"}


class Task(NamedTuple):
    ready: int
    done: int
    used: int
    input_bytes: int
    output_bytes: int
    reason: int


def read_trace(path):
    tasks = {"N": [], "I": []}
    with path.open() as src:
        wall, cpu, calls, tfm, tfm_cpu, count = map(int, src.readline().split())
        reads, size, work, first, span, wait = map(int, src.readline().split())
        if not (reads > 0 and size > 0 and 0 <= first <= wait <= work <= span <= wall
                and work - wait <= span - work):
            raise ValueError(f"invalid format trace in {path}")
        previous = 0
        for line in src:
            kind, *fields = line.split()
            task = Task(*map(int, fields))
            if not (kind in tasks and previous <= task.ready <= task.done <= task.used <= wall
                    and task.reason in REASONS and (task.reason == 7) == (kind == "I")
                    and min(task.input_bytes, task.output_bytes) >= 0):
                raise ValueError(f"invalid task in {path}: {line}")
            previous = task.done
            tasks[kind].append(task)
    if count != sum(map(len, tasks.values())):
        raise ValueError(f"truncated trace in {path}")
    # gzip is a single stream. Even free buffering cannot hide the first
    # request or overlap more work than the gaps before the last return.
    stats = dict(wall_ns=wall, self_cpu_ns=cpu, off_cpu_ns=wall-cpu,
                 tfm_calls=calls, tfm_wall_ns=tfm, tfm_self_cpu_ns=tfm_cpu,
                 gzread_calls=reads, fmt_bytes=size, gzread_ns=work,
                 first_gzread_ns=first, read_span_ns=span, read_overlap_cap_ns=work-wait)
    return stats, tasks


def timeline(tasks):
    """Remove candidate work once, including work between another task's ready and use."""
    events = []
    pending = []
    starts = []
    gaps = []
    removed = peak = 0
    for i, task in enumerate(tasks):
        while pending and pending[0][0] <= task.ready:
            used, j = heapq.heappop(pending)
            events.append((used - removed, j, False))
            gaps.append(used - removed - starts[j])
        if pending and pending[0][0] < task.done:
            raise ValueError("result used during another task")
        starts.append(task.ready - removed)
        events.append((starts[-1], i, True))
        removed += task.done - task.ready
        heapq.heappush(pending, (task.used, i))
        peak = max(peak, len(pending))
    for used, j in sorted(pending):
        events.append((used - removed, j, False))
        gaps.append(used - removed - starts[j])
    return events, gaps, peak


def replay(tasks, events, workers, batch=1, handoff=0, copy64=0):
    """Return net ns saved. Keep missed deadlines and slowdowns, never clip at zero."""
    available = [0] * workers
    results = {}
    queued = []
    extra = 0
    for at, i, submit in events:
        if submit:
            extra += ((tasks[i].input_bytes + 63) // 64) * copy64
            queued.append(i)
            if len(queued) < batch:
                continue
        # Dispatch a partial batch before any use, even of an earlier batch.
        if queued:
            extra += handoff // 2
            start = max(at + extra, available[0])
            finish = start + sum(tasks[j].done - tasks[j].ready for j in queued)
            heapq.heapreplace(available, finish)
            # The first consumer pays the result-queue cost once per batch.
            result = [finish, handoff - handoff // 2]
            for j in queued:
                results[j] = result
            queued.clear()
        if not submit:
            result = results.pop(i)
            extra = max(extra, result[0] - at) + result[1]
            result[1] = 0
            extra += ((tasks[i].output_bytes + 63) // 64) * copy64
    return sum(t.done - t.ready for t in tasks) - extra


def distribution(values):
    ordered = sorted(values)
    return dict(p50=median(ordered), p95=ordered[(95 * len(ordered) - 1) // 100], maximum=ordered[-1])


def analyze(passes, costs):
    tasks = [t for group in passes for t in group]
    if not tasks:
        return {"count": 0}
    copy = costs["copy64_ns"]
    scenarios = {"ideal": (1, 0, 0), "busy": (1, costs["window64_ns"], copy),
                 "busy_batch8": (8, costs["window64_ns"], copy),
                 "idle_batch8": (8, costs["window1_ns"], copy)}
    savings = {label: {n: 0 for n in WORKERS} for label in scenarios}
    peak = 0
    gaps = []
    for group in passes:
        events, slack, size = timeline(group)
        peak = max(peak, size)
        gaps.extend(slack)
        for label, params in scenarios.items():
            for n in WORKERS:
                savings[label][n] += replay(group, events, n, *params)
    durations = [t.done - t.ready for t in tasks]
    return dict(count=len(tasks), work_ns=sum(durations), duration_ns=distribution(durations),
                gap_ns=distribution(gaps), peak_outstanding=peak,
                first_use=Counter(REASONS[t.reason] for t in tasks),
                input_bytes=sum(t.input_bytes for t in tasks), output_bytes=sum(t.output_bytes for t in tasks),
                saved_ns=savings)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--survey", required=True, type=Path)
    p.add_argument("--costs", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    require_new_output(args.output, p)
    report = load_json(args.survey / "report.json")
    data = load_json(args.costs)
    costs = {k: round(median(r[k] for r in data)) for k in ("copy64_ns", "window1_ns", "window64_ns")}
    report.update(calibration=data, median_costs_ns=costs, workers=WORKERS)
    for key, case in report["cases"].items():
        count = len(case["control"]["xdv"])
        if not count or case["probe"]["xdv"] != case["control"]["xdv"] or not case["oracle_matched"]:
            raise ValueError(f"{key} lacks matching control")
        paths = [args.survey / key / f"{i+1}.trace" for i in range(count)]
        stats, groups = zip(*(read_trace(path) for path in paths))
        case["trace_sha256"] = [bench.digest(path) for path in paths]
        case["engine"] = stats
        for label, kind in (("nodes", "N"), ("images", "I")):
            case[label] = analyze([g[kind] for g in groups], costs)
        print(key, case["nodes"]["count"], case["images"]["count"], flush=True)
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
