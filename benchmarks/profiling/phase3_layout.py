"""Localize macro wall time without changing the benchmark's source files."""

import argparse
import os
from pathlib import Path
import re
import resource
import subprocess
import tempfile
import time

from common import bench, execution, paired_trials, require_new_output, write_json_atomic


def diagnostic_source():
    text = (bench.ROOT / "synthetic/macro-expansion/main.tex").read_text()
    return (r"\message{BT-READY=\the\elapsedtime}" + "\n" +
            text.replace(r"\begin{document}", r"\begin{document}\message{BT-START=\the\elapsedtime}")
            .replace("Expansion checksum: ", r"\message{BT-END=\the\elapsedtime}Expansion checksum: "))


def measure(engine, fmt, job, env):
    job.mkdir(parents=True)
    (job / "main.tex").write_text(diagnostic_source())
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime
    start = time.perf_counter()
    proc = subprocess.run(execution.xelatex_cmd(engine, "main.tex", fmt, no_pdf=True),
                          cwd=job, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, check=True, timeout=120)
    wall = time.perf_counter() - start
    user = resource.getrusage(resource.RUSAGE_CHILDREN).ru_utime - cpu
    ready, begin, end = [int(v) / 65536 for v in re.findall(rb"BT-\w+=(\d+)", proc.stdout)]
    sample = dict(ready_s=ready, preamble_s=begin-ready, body_s=end-begin, rest_s=wall-end,
                  wall_s=wall, cpu_user_s=user)
    if "BT_COUNT_ALLOC" in env:
        result = re.search(rb"BT-ALLOC (\d+) (\d+) (\d+) (\d+) (\d+)", proc.stdout)
        if not result:
            raise ValueError("allocator probe missing")
        sample["allocations"] = dict(zip(["malloc", "calloc", "realloc", "free", "requested_bytes"],
                                         map(int, result.groups()), strict=True))
    return sample


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--variant", type=Path, action="append", required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--allocator", type=Path)
    args = p.parse_args()
    require_new_output(args.output, p)
    engines = [Path(bench.executable(path)) for path in args.variant]
    fmt = args.format.resolve(strict=True)
    env = execution.clean_env({"BANGTEX_FMT_PREFETCH": "0"}, fixed=True)
    if args.allocator:
        env.update(LD_PRELOAD=str(args.allocator.resolve(strict=True)), BT_COUNT_ALLOC="1")
    by_name = {e.parent.name: e for e in engines}
    if len(by_name) != len(engines):
        p.error("place each binary in a differently named directory")
    with tempfile.TemporaryDirectory() as tmp:
        samples = paired_trials(by_name, lambda key, i: measure(by_name[key], fmt, Path(tmp) / str(i) / key, env),
                                warmups=1, pairs=3)
    report = dict(cpu_affinity=sorted(os.sched_getaffinity(0)), samples=samples,
                  engines={k: bench.digest(e) for k, e in by_name.items()},
                  format_sha256=bench.digest(fmt))
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
