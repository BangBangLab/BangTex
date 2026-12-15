"""Collect queue telemetry separately from the PDF timing gate."""

import argparse
import os
from pathlib import Path
import re
import tempfile

from common import (bench, execution, materialize, require_new_output,
                    reset_bangtex_env, write_json_atomic)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path, required=True)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p)
    engine, before = Path(bench.executable(args.engine)), Path(bench.executable(args.before))
    fmt = args.format.resolve(strict=True)
    report = dict(cpu_affinity=sorted(os.sched_getaffinity(0)), format_sha256=bench.digest(fmt),
                  probe_sha256=bench.digest(engine), before_sha256=bench.digest(before), trials=[])
    with tempfile.TemporaryDirectory() as temp:
        plain = materialize(fmt, Path(temp) / "cache")
        for i in range(-1, 5):
            trial = {}
            for key in ("sync", "on", "off", "plain", "invalid"):
                job = Path(temp) / str(i) / key
                job.mkdir(parents=True)
                (job / "main.tex").write_bytes((bench.ROOT / "synthetic/startup-page/main.tex").read_bytes())
                flag = {"off": "0", "invalid": "yes"}.get(key, "1")
                reset_bangtex_env({"BANGTEX_FMT_PREFETCH": flag})
                binary = before if key == "sync" else engine
                selected = plain if key == "plain" else fmt
                s = bench.execute(execution.xelatex_cmd(binary, "main.tex", selected, no_pdf=True),
                                  job, 60)
                xdv = bench.digest(job / "main.xdv")
                if report.setdefault("xdv_sha256", xdv) != xdv:
                    raise ValueError("XDV mismatch")
                counts = re.findall(r"BT-PREFETCH (\d+) (\d+) (\d+) (\d+) (\d+)", s.output)
                if len(counts) != int(key == "on"):
                    raise ValueError(f"{key}: unexpected worker count {counts}")
                info = dict(wall_s=s.seconds, cpu_s=s.user + s.system, peak_kib=s.peak_kib)
                if counts:
                    names = ["startup_ns", "wait_ns", "copy_ns", "blocked_ns", "peak_slots"]
                    info.update(zip(names, map(int, counts[0]), strict=True))
                trial[key] = info
            if i >= 0:
                report["trials"].append(trial)
        job = Path(temp)
        (job / "seed.tex").write_text("\\dump\n")
        report["write_sha256"] = {}
        for kind, flag in (("gzip", "0"), ("plain", "1")):
            reset_bangtex_env({"BANGTEX_FMT_PREFETCH": "1", "BANGTEX_PLAIN_FMT": flag})
            for binary in (before, engine):
                (job / "seed.fmt").unlink(missing_ok=True)
                s = bench.execute(execution.xelatex_cmd(binary, "seed.tex", ini=True, no_pdf=True,
                                                        progname=None), job, 60)
                if "BT-PREFETCH" in s.output:
                    raise ValueError("unexpected worker while writing")
                digest = bench.digest(job / "seed.fmt")
                if report["write_sha256"].setdefault(kind, digest) != digest:
                    raise ValueError(f"{kind} format output differs")
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
