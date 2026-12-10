"""Collect first-pass XeTeX CPU profiles with gperftools; no perf privileges."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench


DEFAULT_CASES = ("macro-expansion", "paragraph-breaks", "font-metrics", "mixed-bidi",
                 "cjk-paragraphs", "math-layout", "xdv-images", "chess-lecture")

# These are inclusive observations, not a partition of elapsed time. Only use
# names that identify a specific function, subsystem prefix or loaded library.
FRAMES = {
    "format_loading": r"loadfmtfile",
    "macro_call": r"macrocall",
    "expansion": r"^(?:z)?expand$",
    "token_reader": r"^(?:z)?(?:getnext|gettoken|getxtoken)$",
    "paragraph_breaking": r"^(?:z)?(?:linebreak|trybreak|postlinebreak)$",
    "native_measurement": r"measure_native_node",
    "harfbuzz": r"(?:^hb_|^_hb_|libharfbuzz)",
    "script_direction": r"(?:ubidi_|^u?bidi_)",
    "font_lookup": r"(?:XeTeXFontMgr|^FcFont|libfontconfig)",
    "freetype": r"(?:^FT_|^ft_|libfreetype)",
    "path_lookup": r"(?:^kpse|libkpathsea)",
    "deflate_inflate": r"(?:^inflate|^gzread|^libz\.|^\[libz\.)",
    "shipout": r"^(?:z)?shipout$",
}


def stacks(text):
    for block in re.split(r"(?m)^-+\+-+\s*$", text)[1:]:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if lines:
            n, name = lines[0].split(None, 1)
            yield int(n), [name, *lines[1:]]


def summarize(text):
    total = 0
    leaves, inclusive, groups = Counter(), Counter(), Counter()
    group_patterns = {key: re.compile(value) for key, value in FRAMES.items()}
    for count, frames in stacks(text):
        total += count
        leaves[frames[0]] += count
        for name in set(frames):
            inclusive[name] += count
        for key, pattern in group_patterns.items():
            if any(pattern.search(name) for name in frames):
                groups[key] += count
    if not total:
        raise ValueError("no CPU samples; increase frequency or use a longer workload")
    return {"samples": total, "named_stack_samples": dict(groups.most_common()),
            "top_self_samples": dict(leaves.most_common(15)),
            "top_inclusive_samples": dict(inclusive.most_common(20))}


def profile(case, args, engine, fmt, lib):
    profiles = []
    with tempfile.TemporaryDirectory(prefix="xetex-cpu-") as tmp:
        for i in range(args.repeats):
            job = Path(tmp) / f"job-{i}"
            job.mkdir()
            inputs = bench.prepare(case, job)
            raw = Path(tmp) / f"pass-{i}.prof"
            env = {**os.environ, **bench.FIXED_ENV, "LD_PRELOAD": str(lib),
                   "CPUPROFILE": str(raw), "CPUPROFILE_FREQUENCY": str(args.hz)}
            result = subprocess.run([engine, "-progname=xelatex", f"-fmt={fmt}",
                                     "-halt-on-error", "-interaction=nonstopmode",
                                     "-file-line-error", "-no-shell-escape", "-no-pdf", case["main"]],
                                    cwd=job, env=env, capture_output=True, timeout=args.timeout)
            if result.returncode or not raw.is_file():
                raise ValueError((result.stdout + result.stderr)[-4000:].decode(errors="replace"))
            profiles.append(str(raw))
        traces = subprocess.check_output(
            ["go", "tool", "pprof", "-traces", "-symbolize=local", "-sample_index=samples",
             "-unit=count", engine, *profiles], text=True, env={**os.environ, "LC_ALL": "C"})
    return {"inputs_sha256": inputs, **summarize(traces)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--libprofiler", type=Path, required=True)
    parser.add_argument("--case", action="append")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--hz", type=int, default=250)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.repeats, args.hz, args.timeout) < 1 or args.hz > 1000:
        parser.error("positive repeats/timeout and 1..1000 Hz required")
    if args.output.exists():
        parser.error("output already exists")
    engine = bench.executable(args.engine)
    fmt = args.format.resolve(strict=True)
    lib = args.libprofiler.resolve(strict=True)
    cases = bench.select(bench.catalog(), args.case or DEFAULT_CASES)
    report = {"protocol": "first fresh pass, -no-pdf; CPU samples in XeTeX process only",
              "frequency_hz": args.hz, "repetitions": args.repeats,
              "engine_sha256": bench.digest(Path(engine)), "format_sha256": bench.digest(fmt),
              "engine_version": bench.command_text([engine, "--version"]).splitlines()[0],
              "libprofiler_sha256": bench.digest(lib), "go_version": bench.command_text(["go", "version"]),
              "named_stack_patterns": FRAMES, "cases": {}}
    for key, case in cases.items():
        result = profile(case, args, engine, fmt, lib)
        print(key, result["samples"], "CPU samples", flush=True)
        report["cases"][key] = result
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
