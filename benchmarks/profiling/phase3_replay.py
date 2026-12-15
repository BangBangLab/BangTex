"""Measure synchronous reads, then replay a bounded sequential gzip producer."""

import argparse
import gzip
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time
import zlib

from common import bench, execution, load_json, require_new_output, write_json_atomic

BLOCKS = (64, 256, 512, 1024)
DEPTHS = (2, 4, 8)
MIN_GAIN_NS = 15_000_000


def replay(reads, chunks, block, depth):
    """Both clocks start at the first request. No startup or lock costs."""
    if block <= 0 or depth <= 0 or block * depth > 8 << 20:
        raise ValueError("invalid ring capacity")
    size = 0
    for i, (offset, n, decode, copy) in enumerate(chunks):
        if offset != size or not 0 < n <= block or (n != block and i + 1 < len(chunks)):
            raise ValueError("noncontiguous chunks")
        if min(decode, copy) < 0:
            raise ValueError("negative chunk duration")
        size += n
    released = []
    pos = sync = consumer = producer = wait = copied = gaps = backpressure = 0
    for offset, n, gap, duration in reads:
        if offset != pos or min(n, gap, duration) < 0 or pos + n > size:
            raise ValueError("invalid read")
        sync += duration + gap
        gaps += gap
        consumer += gap
        while n:
            i = len(released)
            start, length, decode, copy = chunks[i]
            if pos == start:
                # A slot cannot be reused until the last byte has been copied.
                free = released[i - depth] if i >= depth else 0
                blocked = max(0, free - producer)
                backpressure += blocked
                producer += blocked + decode
                stall = max(0, producer - consumer)
                wait += stall
                consumer += stall
            end = min(pos + n, start + length)
            cost = (copy * (end - start) // length - copy * (pos - start) // length)
            copied += cost
            consumer += cost
            n -= end - pos
            pos = end
            if pos == start + length:
                released.append(consumer)
    if not size or pos != size:
        raise ValueError("incomplete trace")
    return dict(sync_ns=sync, gap_ns=gaps, copy_ns=copied, wait_ns=wait,
                producer_blocked_ns=backpressure, model_ns=consumer, gain_ns=sync - consumer,
                capacity_bytes=block * depth)


def rows(data):
    return [tuple(map(int, line.split())) for line in data.splitlines()]


def summarize(trials):
    if not trials:
        raise ValueError("no measurements")
    medians = {k: statistics.median(t["models"][k]["gain_ns"] for t in trials)
               for k in trials[0]["models"]}
    best = max(medians, key=medians.get)
    return dict(median_gain_ns=medians, best=best, threshold_ns=MIN_GAIN_NS,
                prototype=medians[best] >= MIN_GAIN_NS)


def compile_page(engine, fmt, trace):
    with tempfile.TemporaryDirectory() as temp:
        job = Path(temp)
        (job / "main.tex").write_bytes((bench.ROOT / "synthetic/startup-page/main.tex").read_bytes())
        overrides = {"BANGTEX_FMT_PREFETCH": "0"}
        if trace:
            overrides["BANGTEX_READ_TRACE"] = str(job / "reads")
        env = execution.clean_env(overrides, fixed=True)
        start = time.perf_counter_ns()
        subprocess.run(execution.xelatex_cmd(engine, "main.tex", fmt, no_pdf=True),
                       cwd=job, env=env, check=True, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, timeout=60)
        elapsed = time.perf_counter_ns() - start
        return elapsed, bench.digest(job / "main.xdv"), (job / "reads").read_bytes() if trace else None


def collect(args):
    origin = gzip.decompress(args.format.read_bytes())
    crc = f"{zlib.crc32(origin):08x}"
    probe, chunks = args.probe / "bangtex", args.probe / "chunks"
    report = dict(cpu_affinity=sorted(os.sched_getaffinity(0)), fixed_env=bench.FIXED_ENV,
                  format_sha256=bench.digest(args.format), bytes=len(origin), crc32=crc,
                  engine_sha256=bench.digest(args.engine), probe_sha256=bench.digest(probe),
                  chunks_sha256=bench.digest(chunks), trials=[])
    raw = bytearray()
    for i in range(-1, args.repeats):
        control, xdv, _ = compile_page(args.engine, args.format, False)
        elapsed, observed, trace = compile_page(probe, args.format, True)
        if observed != xdv or report.setdefault("xdv_sha256", xdv) != xdv:
            raise ValueError("XDV mismatch")
        reads = rows(trace)
        if report.setdefault("calls", len(reads)) != len(reads):
            raise ValueError("different number of requests")
        trial = dict(control_ns=control, probe_ns=elapsed, chunks={}, models={})
        order = BLOCKS[i % len(BLOCKS):] + BLOCKS[:i % len(BLOCKS)]
        for kib in order:
            block = kib << 10
            result = subprocess.run([chunks, args.format, str(len(origin)), str(block)],
                                    check=True, capture_output=True, timeout=60)
            if result.stderr.decode().strip() != crc:
                raise ValueError("chunk CRC mismatch")
            data = rows(result.stdout)
            trial["chunks"][str(kib)] = data
            for depth in DEPTHS:
                trial["models"][f"{kib}x{depth}"] = replay(reads, data, block, depth)
        if i >= 0:
            raw.extend(trace)
            report["trials"].append(trial)
        print(i, {k: round(v["gain_ns"] / 1e6, 2) for k, v in trial["models"].items()}, flush=True)
    report.update(summarize(report["trials"]))
    path = args.output.with_suffix(".trace.gz")
    path.write_bytes(gzip.compress(bytes(raw), mtime=0))
    report["trace_sha256"] = bench.digest(path)
    write_json_atomic(args.output, report, compact=True)


def verify(path):
    report = load_json(path)
    trace = path.with_suffix(".trace.gz")
    if bench.digest(trace) != report["trace_sha256"]:
        raise ValueError("trace digest mismatch")
    raw = rows(gzip.decompress(trace.read_bytes()))
    count = report["calls"]
    if len(raw) != count * len(report["trials"]):
        raise ValueError("wrong trace length")
    for i, trial in enumerate(report["trials"]):
        reads = raw[i * count:(i + 1) * count]
        models = {f"{kib}x{depth}": replay(reads, trial["chunks"][str(kib)], kib << 10, depth)
                  for kib in BLOCKS for depth in DEPTHS}
        if models != trial["models"]:
            raise ValueError("model mismatch")
    result = summarize(report["trials"])
    if any(report[k] != v for k, v in result.items()):
        raise ValueError("decision mismatch")
    print(result)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path)
    p.add_argument("--probe", type=Path)
    p.add_argument("--format", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--verify", action="store_true")
    args = p.parse_args()
    if not args.verify:
        require_new_output(args.output, p)
        if args.repeats < 3 or not (args.engine and args.probe and args.format):
            p.error("provide --engine, --probe, --format and at least three repeats")
        args.engine = Path(bench.executable(args.engine))
        args.probe = args.probe.resolve(strict=True)
        args.format = args.format.resolve(strict=True)
        collect(args)
    verify(args.output)


if __name__ == "__main__":
    main()
