"""Check previously supported CLI workflows against a frozen copy of the old tools."""

import argparse
from pathlib import Path
import tempfile
from unittest.mock import patch

from common import (bench, comparison, is_regression, metrics, oracle_digest, paired_trials,
                    require_new_output, strip_oracle, tool_digests, write_json_atomic as write)
from phase5 import metadata, phase4_workflow as old, switches


def score(runs):
    result = {}
    for stage in ("initial", "unchanged"):
        pair = {k: [s[stage] for s in samples] for k, samples in runs.items()}
        if set(pair) != {"before", "candidate"} or any(len(samples) != 6 for samples in pair.values()):
            raise ValueError("expected six complete pairs")
        diff = comparison(pair, "candidate")
        result[stage] = dict(diff, **{k: metrics(v) for k, v in pair.items()},
                             recheck=is_regression(diff))
    return result


def controls(case, args, reference, mode):
    expected = oracle_digest(strip_oracle(reference["oracle"]))

    def one(tool, _):
        with tempfile.TemporaryDirectory() as tmp, patch.object(old, "TOOL", getattr(args, tool)):
            job = Path(tmp) / "job"
            job.mkdir()
            if old.organize(case, job) != reference["inputs_sha256"]:
                raise ValueError("inputs changed")
            row = {}
            for stage in ("initial", "unchanged"):
                item, sha = old.measure(case, job, args, mode, Path(tmp) / "cache")
                if sha != expected or (mode == "preamble" and item["cache"] != (
                        "built" if stage == "initial" else "hit")):
                    raise ValueError("unexpected output or cache state")
                row[stage] = item
            return row

    runs = paired_trials(("before", "candidate"), one, warmups=1, pairs=6,
                         on_round=lambda i: print(case["id"], mode, i, flush=True))
    return dict(samples=runs, summary=score(runs), oracle_sha256=expected)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--config-log", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--host-id", required=True)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--candidate", type=Path, default=old.TOOL)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--case", action="append", choices=old.CASES)
    args = p.parse_args()
    require_new_output(args.output, p, "choose a fresh path")
    args.timeout, args.command = 240, "controls"
    args.engine, args.format = bench.executable(args.engine), args.format.resolve(strict=True)
    args.before, args.candidate = args.before.resolve(strict=True), args.candidate.resolve(strict=True)
    switches("default")
    cases = bench.select(bench.catalog("full"), args.case or old.CASES)
    report, ref = metadata(args, cases)
    report.update(warmups=1, pairs=6, order="AB/BA", tools={
        k: tool_digests(getattr(args, k)) for k in ("before", "candidate")})
    for key, case in cases.items():
        modes = ["last_plain"] + (["preamble"] if key in old.HEADERS else [])
        report["cases"][key] = {mode: controls(case, args, ref["cases"][key], mode) for mode in modes}
        write(args.output, report)
    report["complete"] = True
    write(args.output, report)


if __name__ == "__main__":
    main()
