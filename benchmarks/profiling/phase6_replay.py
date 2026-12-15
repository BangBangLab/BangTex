"""Verify saved edit traces and scan additional earlier candidate boundaries."""

import argparse
from collections import Counter
import gzip
import hashlib
from pathlib import Path

from common import (bench, load_json as load, open_traces, require_new_output,
                    write_json_atomic as write)
from phase6 import decode
from phase6_history import CASES
from phase6_model import barriers, decision, estimate, landmark


def audit(rows, begin, stop):
    """A local structural test can disqualify a point, never certify restoration."""
    counts, rejects = Counter(), Counter()
    candidates = quiet = 0
    for index, row in enumerate(rows[:stop + 1]):
        if index > begin and row["event"] in ("input", "line", "ship_out", "leave"):
            candidates += 1
            reasons = barriers(row, counts, True, True, True)
            rejects.update(reasons)
            if not reasons:
                quiet += 1
        counts[row["event"]] += 1
    return dict(landmarks=candidates, rejected_by=rejects, locally_quiet=quiet)


def replay(row, data, read):
    total, quiet, reasons = 0, 0, Counter()
    for expected in row["passes"]:
        raw = read(expected["trace"])
        if hashlib.sha256(raw).hexdigest() != expected["trace_sha256"]:
            raise ValueError("trace digest mismatch")
        events, end = decode(gzip.decompress(raw))
        if (Counter(e["event"] for e in events) != expected["events"]
                or any(expected[k] != v for k, v in end.items())):
            raise ValueError("inconsistent event totals")
        start = landmark(events, ("line", row["body_line"]))
        stop = landmark(events, row["target"])
        if stop is None or stop < start:
            if expected["upper_ns"] or "boundary" in expected:
                raise ValueError("invalid baseline or pre-body estimate")
            continue
        if (events[stop] != expected["boundary"]
                or events[stop]["ns"] - events[start]["ns"] != expected["upper_ns"]):
            raise ValueError("landmark mismatch")
        result = audit(events, start, stop)
        total += result["landmarks"]
        quiet += result["locally_quiet"]
        reasons.update(result["rejected_by"])
    if estimate(row, data["calibration"]) != row["estimate"]:
        raise ValueError("cost model disagrees with measured data")
    return dict(landmarks=total, locally_quiet=quiet, rejected_by=reasons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    parser.add_argument("--traces", type=Path, required=True, help="trace root or ZIP of that root")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require_new_output(args.output, parser, "use a new path")
    cases, checks = {}, {}
    identity = None
    for path in args.reports:
        d = load(path)
        sig = (d["host"], d["environment"]["engine_sha256"], d["baseline_sha256"], d["probe_sha256"])
        if (not d["complete"] or d["command"] != "edits" or cases.keys() & d["cases"].keys()
                or (identity is not None and sig != identity)):
            parser.error("expected complete, disjoint histories from one experiment")
        identity = sig
        cases.update(d["cases"])
    if set(cases) != set(CASES):
        parser.error("all five edit histories required")
    with open_traces(args.traces) as read:
        for key, data in cases.items():
            checks[key] = {
                label: replay(row, data, lambda name, key=key: read(name, key))
                for label, row in data["edits"].items()
            }
    write(args.output, dict(histories={p.name: bench.digest(p) for p in args.reports},
                            checks=checks, decision=decision(cases)))


if __name__ == "__main__":
    main()
