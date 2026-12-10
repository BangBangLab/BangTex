"""Check unspaced and letterspaced words against the preceding build."""

import argparse
import json
from pathlib import Path
import statistics

from bidi_runs import bench, compile_or_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("before", "after", "fmt", "output"):
        parser.add_argument("--" + k, required=True, type=Path)
    args = parser.parse_args()
    fmt = args.fmt.resolve(strict=True)
    fixtures = Path(__file__).with_suffix(".tex")
    engines = {k: getattr(args, k).resolve(strict=True) for k in ("before", "after")}
    report = {"engine_sha256": {k: bench.digest(p) for k, p in engines.items()},
              "fmt_sha256": bench.digest(fmt), "fixture_sha256": bench.digest(fixtures),
              "iterations": 32000, "timing": "fresh -no-pdf pass", "spacing": {}}
    if args.output.exists():
        parser.error("new output required")
    for spacing in (0, 1):
        xdv = None
        samples = {k: [] for k in engines}
        kwargs = {"fixture": fixtures, "prefix": rf"\def\SampleSpacing{{{spacing}}}",
                  "symbol": "getGlyphAdvances"}
        for i in range(4):
            for key in (("before", "after") if i % 2 == 0 else ("after", "before")):
                elapsed, got, oracle = compile_or_count(engines[key], fmt, 32000, **kwargs)
                if xdv is None:
                    xdv, ref = got, oracle
                if got != xdv or oracle != ref:
                    raise ValueError(f"spacing {spacing}: output changed")
                samples[key].append(elapsed)
                print(spacing, key, elapsed, flush=True)
        counts = {k: [compile_or_count(e, fmt, n, count=True, **kwargs) for n in (0, 4)]
                  for k, e in engines.items()}
        delta = {k: v[1] - v[0] for k, v in counts.items()}
        if delta["before"] <= 0 or delta["after"] != (delta["before"] if spacing else 0):
            raise ValueError(f"unexpected getGlyphAdvances call counts: {counts}")
        report["spacing"][spacing] = {"xdv_sha256": xdv, "oracle_matched": True,
                                      "samples_s": samples, "extra_calls_for_four_boxes": delta,
                                      "medians_s": {k: statistics.median(v) for k, v in samples.items()}}
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
