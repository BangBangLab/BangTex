"""Compare two engine builds in alternating order against the original PDF oracle."""

import argparse
from pathlib import Path
import statistics

from common import (bench, load_json, paired_trials, require_new_output,
                    reset_bangtex_env, write_json_atomic)
from ablation import trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patch", choices=["tfm", "glyph", "bidi", "ascii", "installed-tfm"])
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--format", required=True, type=Path)
    parser.add_argument("--baseline", type=Path,
                        default=bench.ROOT / "baselines/repo-bc89c789-linux.json")
    parser.add_argument("--case", action="append")
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    if args.pairs <= 0 or args.pairs % 2:
        parser.error("use a positive even number of pairs")
    fmt = args.format.resolve(strict=True)
    engines = {k: bench.executable(getattr(args, k)) for k in ("before", "after")}
    baseline = load_json(args.baseline)
    if (baseline["mode"] != "pdf" or baseline["errors"]
            or bench.digest(fmt) != baseline["environment"]["format_sha256"]):
        parser.error("expected a successful PDF-mode baseline and matching format")
    defaults = {"tfm": ["homework-cn"], "installed-tfm": ["homework-cn"],
                "glyph": ["font-metrics", "shaping-isolation", "persian-dropcap", "ams-testmath"],
                "bidi": ["mixed-bidi", "persian-dropcap", "shaping-isolation", "paragraph-breaks"],
                "ascii": ["font-metrics", "paragraph-breaks", "ams-guide", "mixed-bidi"]
                }[args.patch]
    cases = bench.select(bench.catalog(), args.case or defaults)
    report = {"patch": args.patch, "pairs": args.pairs, "baseline_sha256": bench.digest(args.baseline),
              "format_sha256": bench.digest(fmt), "engines": {k: bench.digest(Path(v))
              for k, v in engines.items()}, "cases": {}}
    for key, case in cases.items():
        if "bibtex_after_pass" in case or case.get("tools"):
            parser.error("this paired diagnostic only supports XeLaTeX-only recipes")
        reference = baseline["cases"][key]

        def one(label, _):
            overrides = {}
            if args.patch == "installed-tfm" and label == "after":
                overrides["BANGTEX_PROBE_INSTALLED_TFM_ONLY"] = "1"
            if args.patch == "installed-tfm" or (args.patch == "tfm" and label == "after"):
                overrides["XETEX_CACHE_FAILED_TFM"] = "1"
            reset_bangtex_env(overrides)
            result = trial(case, engines[label], fmt, reference, [], 240)
            print(f"{key} {label}: {result['wall_s']:.3f} s; "
                  f"{sum(result['missfont_log'].values())} missfont entries", flush=True)
            return result

        samples = paired_trials(("before", "after"), one, warmups=0, pairs=args.pairs)
        report["cases"][key] = {"samples": samples, "inputs_sha256": reference["inputs_sha256"],
                                "oracle_matched": True, "median_s": {k: statistics.median(
                                    sample["wall_s"] for sample in vals) for k, vals in samples.items()}}
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
