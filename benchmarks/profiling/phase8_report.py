"""Recompute the paired font checks and the conditional body-reuse gate."""

import argparse
from pathlib import Path

from common import (bench, check_recheck_regressions, load_json as load, require_new_output,
                    write_json_atomic as write)
from phase6_history import CASES as HISTORIES
from phase7 import PROFILES
from phase8_body import estimate
from phase8_font import CASES, score


def body_result(row, saved):
    last = saved["edits"]["last"]
    if (row["inputs_sha256"] != saved["inputs_sha256"] or row["upstream"] != saved["upstream"]
            or row["history_sha256"] != last["history_sha256"] or row["xdv"] != last["xdv"]
            or row["target"] not in last["changed_files"] or row["line"] < 1):
        raise ValueError("wrong history or edit")
    checked = []
    for p, ref in zip(row["passes"], last["passes"], strict=True):
        barriers = set(ref["barriers"]) & {"aux-changed", "xdv-prefix-changed", "external-inputs-changed"}
        if barriers:
            if p["action"] != "full" or set(p["reasons"]) != barriers:
                raise ValueError("unverified dependencies or output")
        elif (p["action"] != "checked" or not p["journal_bytes"] or not p["external_inputs"]
              or not p["prefix_events"].get("6") or not p["old_child_private_dirty_kib"]
              or p["old_child_private_dirty_kib"] > p["old_child_rss_kib"]):
            raise ValueError("missing replay evidence")
        else:
            checked.append(p)
    result = estimate(row, last)
    if result != row["estimate"]:
        raise ValueError("inconsistent costs")
    # Sensitivity check. Give all external dependency checks zero cost,
    # including the initial hash, but retain local bytes and real fork costs.
    hashes = sum(p["costs_ns"]["hash"] + p["costs_ns"]["recheck"] for p in checked)
    net = result["estimated_s"] + hashes / 1e9
    return dict(result, zero_external_hash_pct=100*net/result["reference_s"],
                checked=len(checked), fallback=len(row["passes"])-len(checked),
                largest_journal=max((p["journal_bytes"] for p in checked), default=0),
                largest_private_kib=max((p["old_child_private_dirty_kib"] for p in checked), default=0))


def report(paths, histories):
    body, fonts, single, repeats, queries, sources = {}, {}, {}, {}, {}, {}
    identity = tools = probe = None
    catalog = bench.catalog("full")
    affinity = {}
    for path in sorted(paths):
        raw = load(path)
        env = raw["environment"]
        group = (raw["host"], env["platform"], env["cpu"], env["engine_sha256"],
                 env["format_sha256"], env["font_inventory_sha256"], env["fixed_env"],
                 raw["build"]["config_sha256"], raw["driver_sha256"], raw["baseline_sha256"])
        cpus = set(raw["cpu_affinity"])
        if (identity not in (None, group) or not raw["complete"] or not cpus
                or path.name in sources or not raw["cases"]):
            raise ValueError("duplicate, mismatched or incomplete measurement")
        identity = group
        sources[path.name] = bench.digest(path)
        if raw["command"] == "phase8-body":
            if probe not in (None, raw["probe_sha256"]):
                raise ValueError("different diagnostic build")
            probe = raw["probe_sha256"]
            for key, row in raw["cases"].items():
                if key not in HISTORIES or key in body:
                    raise ValueError("duplicate or unknown history")
                source = histories / (key + ".json")
                if raw["histories"][key] != bench.digest(source):
                    raise ValueError("changed reference")
                saved = load(source)
                if (not saved["complete"] or saved["command"] != "edits"
                        or saved["baseline_sha256"] != raw["baseline_sha256"]
                        or saved["host"] != raw["host"]):
                    raise ValueError("wrong local reference")
                body[key] = body_result(row, saved["cases"][key])
            continue
        if (raw["pairs"] != 6 or raw["warmups"] != 1 or raw["order"] != "AB/BA"
                or tools not in (None, raw["tools"])):
            raise ValueError("inconsistent pairing or scripts")
        tools = raw["tools"]
        if raw["command"] == "phase8-queries":
            row = raw["cases"]["fontconfig"]
            mode = "single" if len(cpus) == 1 else "multi"
            counts = {s["config_files"] for group in row["samples"].values() for s in group}
            if (mode in queries or len(counts) != 1 or min(counts) < 1
                    or score(row["samples"], "none") != row["summary"]):
                raise ValueError("invalid Fontconfig checks")
            queries[mode] = dict(row["summary"], config_files=counts.pop())
            continue
        if raw["command"] != "phase8-font":
            raise ValueError("unexpected measurement")
        repeat = path.name.endswith("-recheck.json")
        dest = repeats if repeat else single if len(cpus) == 1 else fonts
        for key, row in raw["cases"].items():
            stages = {"prepare", "unchanged", "body"} if key in PROFILES else {"prepare", "unchanged"}
            if (key in dest or key not in CASES or set(row["stages"]) != stages
                    or row["pdf_policy"] != ("every" if key in PROFILES else "last")
                    or row["passes"] != catalog[key]["passes"]):
                raise ValueError("wrong CLI recipe")
            if dest is not single:
                affinity[key, repeat] = cpus
            dest[key] = {}
            for stage, data in row["stages"].items():
                measured = score(data["samples"])
                if measured != data["summary"]:
                    raise ValueError("inconsistent timing")
                dest[key][stage] = measured
    if (set(body) != set(HISTORIES) or set(fonts) != set(CASES) or set(queries) != {"single", "multi"}
            or not {"exam-table", "bibtex-citations"} <= single.keys()):
        raise ValueError("incomplete Phase 8 matrix")
    regressions = check_recheck_regressions(fonts, repeats, affinity, nested_modes=False)
    qualified = sorted(key for key, row in body.items() if row["clears_cost_gate"])
    # No way to infer general replay safety from an equal trace for one edit.
    return dict(sources=sources, tools=tools, queries=queries, font=fonts, single=single, recheck=repeats,
                regressions=regressions, body=body, clears_cost_gate=qualified,
                meets_project_count=len(qualified) >= 2 and any("source_dir" in catalog[k] for k in qualified))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reports", type=Path, nargs="+")
    p.add_argument("--histories", type=Path, default=Path(__file__).with_name("phase6-data"))
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p, "choose a new report path")
    write(args.output, report(args.reports, args.histories))


if __name__ == "__main__":
    main()
