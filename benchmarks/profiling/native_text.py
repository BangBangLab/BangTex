"""Alternate two engines on a fresh copy of each single-pass native-text case."""

import argparse
import os
from pathlib import Path
import shutil
import tempfile

from common import (bench, comparison, execution, metrics, paired_trials,
                    require_new_output, reset_bangtex_env, write_json_atomic)


def prepare(key, directory):
    """Hold the total number of words fixed while changing paragraph length."""
    if key in ("words-64", "words-512", "words-4096"):
        size = int(key.split("-")[1])
        words = " ".join(["office", "fox", "world", "cat"] * (size // 4))
        source = directory / "main.tex"
        source.write_text("\\documentclass{article}\n\\begin{document}\n"
                          + ("\\noindent " + words + "\\par\n") * (8192 // size)
                          + "\\end{document}\n")
        return source.name, bench.digest(source)
    if key in ("short-words", "glyph-transforms"):
        source = directory / "main.tex"
        if key == "short-words":
            tex = Path(__file__).with_name("shaper_memory.tex").read_text()
            source.write_text("\\def\\StressCount{40000}\n" + tex)
        else:
            shutil.copyfile(Path(__file__).with_name("native_positions.tex"), source)
        return source.name, bench.digest(source)
    cases = {**bench.catalog("full"), **bench.catalog("stress", seed=20261213)}
    case = bench.select(cases, [key])[key]
    if case.get("passes") != 1 or case.get("tools") or case.get("edits"):
        raise ValueError(f"{key} is not a single-pass case")
    return case["main"], bench.prepare(case, directory)


def measure(key, engines, fmt, mode, pairs):
    with tempfile.TemporaryDirectory(prefix="bangtex-native-") as tmp:
        source = Path(tmp) / "inputs"
        source.mkdir()
        main, inputs = prepare(key, source)
        stem = Path(main).stem
        job = Path(tmp) / "job"
        reference = None

        def one(label, _):
            nonlocal reference
            shutil.copytree(source, job)
            cmd = execution.xelatex_cmd(engines[label], main, fmt, no_pdf=mode == "xdv")
            result = execution.execute(cmd, job, 240)
            hashes = {ext: bench.digest(job / f"{stem}.{ext}") for ext in (mode, "aux")}
            if reference is None:
                reference = hashes
            elif reference != hashes:
                raise ValueError(f"{key} {label} changed output: {hashes} vs {reference}")
            shutil.rmtree(job)
            return dict(total_s=result.seconds, cpu_s=result.user + result.system,
                        peak_kib=result.peak_kib)

        samples = paired_trials(("before", "after"), one, pairs=pairs)
        diff = comparison(samples, "after")
        print(f"{key}: {diff['gain_pct']:+.2f}% ({diff['wins']}/{pairs})", flush=True)
        return dict(inputs_sha256=inputs, output_sha256=reference, samples=samples,
                    metrics={k: metrics(v) for k, v in samples.items()}, comparison=diff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("before", "after", "fmt", "output"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--mode", choices=("xdv", "pdf"), required=True)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("cases", nargs="+")
    args = parser.parse_args()
    require_new_output(args.output, parser)
    if args.pairs < 2 or args.pairs % 2:
        parser.error("use a positive even number of pairs")
    engines = {label: bench.executable(getattr(args, label)) for label in ("before", "after")}
    fmt = args.fmt.resolve(strict=True)
    reset_bangtex_env(fixed=True)
    report = dict(mode=args.mode, pairs=args.pairs, warmups=1, fmt_sha256=bench.digest(fmt),
                  engine_sha256={k: bench.digest(v) for k, v in engines.items()},
                  affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
                  cases={})
    for key in args.cases:
        report["cases"][key] = measure(key, engines, fmt, args.mode, args.pairs)
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
