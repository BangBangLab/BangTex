"""Check unspaced and letterspaced words against the preceding build."""

import argparse
from pathlib import Path
import statistics

from common import bench, paired_trials, require_new_output, write_json_atomic
from bidi_runs import compile_or_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("before", "after", "fmt", "output"):
        parser.add_argument("--" + k, required=True, type=Path)
    args = parser.parse_args()
    require_new_output(args.output, parser, "new output required")
    fmt = args.fmt.resolve(strict=True)
    fixtures = Path(__file__).with_suffix(".tex")
    engines = {k: Path(bench.executable(getattr(args, k))) for k in ("before", "after")}
    report = {"engine_sha256": {k: bench.digest(p) for k, p in engines.items()},
              "fmt_sha256": bench.digest(fmt), "fixture_sha256": bench.digest(fixtures),
              "iterations": 32000, "timing": "fresh -no-pdf pass", "spacing": {}}
    for spacing in (0, 1):
        xdv = ref = None
        kwargs = {"fixture": fixtures, "prefix": rf"\def\SampleSpacing{{{spacing}}}",
                  "symbol": "getGlyphAdvances"}

        def one(key, _):
            nonlocal xdv, ref
            elapsed, got, oracle = compile_or_count(engines[key], fmt, 32000, **kwargs)
            if xdv is None:
                xdv, ref = got, oracle
            if got != xdv or oracle != ref:
                raise ValueError(f"spacing {spacing}: output changed")
            print(spacing, key, elapsed, flush=True)
            return elapsed

        samples = paired_trials(("before", "after"), one, warmups=0, pairs=4)
        counts = {k: [compile_or_count(e, fmt, n, count=True, **kwargs) for n in (0, 4)]
                  for k, e in engines.items()}
        delta = {k: v[1] - v[0] for k, v in counts.items()}
        if delta["before"] <= 0 or delta["after"] != (delta["before"] if spacing else 0):
            raise ValueError(f"unexpected getGlyphAdvances call counts: {counts}")
        report["spacing"][spacing] = {"xdv_sha256": xdv, "oracle_matched": True,
                                      "samples_s": samples, "extra_calls_for_four_boxes": delta,
                                      "medians_s": {k: statistics.median(v) for k, v in samples.items()}}
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
