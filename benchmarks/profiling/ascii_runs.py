"""Probe the guarded printable-ASCII LTR route and exercise its exclusions."""

import argparse
from pathlib import Path
import statistics
import subprocess
import re

from common import bench, paired_trials, require_new_output, write_json_atomic
from bidi_runs import compile_or_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "fmt", "output"):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    require_new_output(args.output, parser, "choose a new output")
    engines = {k: Path(bench.executable(getattr(args, k))) for k in ("before", "after")}
    fmt = args.fmt.resolve(strict=True)
    fixture = Path(__file__).with_suffix(".tex")
    syms = subprocess.check_output(["nm", "-g", engines["before"]], text=True)
    symbol = re.search(r" T (ubidi_setPara(?:_\d+)?)$", syms, re.M)[1]
    report = {"engines": {k: bench.digest(v) for k, v in engines.items()},
              "format_sha256": bench.digest(fmt), "fixture_sha256": bench.digest(fixture),
              "timing": "fresh first -no-pdf pass, no driver", "probes": {}}
    for mode, name in enumerate(("ascii", "mixed", "bidi-control", "rtl-script")):
        opts = {"fixture": fixture, "prefix": rf"\def\ProbeMode{{{mode}}}", "symbol": symbol}
        n = 180000 if mode == 0 else 4
        counts = {k: [compile_or_count(e, fmt, i, count=True, **opts) for i in (0, 4)]
                  for k, e in engines.items()}
        delta = {k: v[1] - v[0] for k, v in counts.items()}
        if delta["before"] <= 0 or delta["after"] != (delta["before"] if mode else 0):
            raise ValueError(f"{name}: unexpected ICU calls {counts}")
        ref = None

        def one(label, _):
            nonlocal ref
            elapsed, xdv, oracle = compile_or_count(engines[label], fmt, n, **opts)
            if ref is None:
                ref = xdv, oracle
            if (xdv, oracle) != ref:
                raise ValueError(f"{name}: output changed")
            return elapsed

        samples = paired_trials(("before", "after"), one, warmups=0, pairs=4 if mode == 0 else 1)
        result = {"iterations": n, "extra_icu_calls_for_four_boxes": delta,
                  "xdv_sha256": ref[0], "oracle_matched": True}
        if mode == 0:
            result.update(samples_s=samples, medians_s={k: statistics.median(v) for k, v in samples.items()})
        report["probes"][name] = result
        print(name, result, flush=True)
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
