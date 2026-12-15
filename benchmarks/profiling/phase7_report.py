"""Recompute Phase 7 gates and verify every saved preamble trace off-line."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import statistics

from common import (bench, check_recheck_regressions, load_json as load, open_traces,
                    require_new_output, write_json_atomic as write)
from phase7 import CASES, PROFILES, score
from phase7_audit import analyze, SENSITIVE
from phase7_controls import score as control_score
import bangtex_preamble as pre


def verify_trace(record, read):
    name = record["trace"]
    if Path(name).name != name:
        raise ValueError("invalid trace name")
    packed = read(name)
    if hashlib.sha256(packed).hexdigest() != record["sha256"]:
        raise ValueError(f"{name}: trace checksum")
    rows = json.loads(gzip.decompress(packed))
    measured = analyze(rows, record["body_line"])
    if any(record[k] != v for k, v in measured.items()):
        raise ValueError(f"{name}: inconsistent attribution")
    # Isolate nested class operations from the later packages, including
    # deferred hooks running during the main file's begin-document line.
    sites, inputs = Counter(), []
    begin = None
    for stamp, event, arg, _, line, path in rows:
        if event == "input":
            inputs.append(Path(path).name)
        if event == "leave":
            inputs.pop()
        if event == "line" and line == record["body_line"] - 1:
            begin = stamp
        if len(inputs) >= 2 and inputs[1].endswith(".cls") and event in SENSITIVE | {"read"}:
            sites[f"{inputs[-1]}:{line} {event} {arg}"] += 1
    if begin is None:
        raise ValueError(f"{name}: missing begin-document marker")
    return sites, rows[-1][0] - begin


def summarize(passes, read):
    spans, own, sites, events = Counter(), Counter(), Counter(), Counter()
    hooks = 0
    for record in passes:
        observed, elapsed = verify_trace(record, read)
        sites.update(observed)
        hooks += elapsed
        spans.update(record["inclusive_ns"])
        own.update(record["exclusive_ns"])
        events.update(record["events"])
    # Format spans precede main input. File spans include nested work.
    return dict(passes=len(passes), preamble_ns=sum(own.values()), begin_document_ns=hooks,
                format_ns=spans["format"], reload_ns=spans["reload"], class_sites=dict(sites),
                font_ns=own["font"], lookup_ns=own["lookup"], events=dict(events),
                top_files_ns=dict(Counter({k: v for k, v in spans.items() if "." in k}).most_common(8)))


def check_history(key, data, read):
    states = data["states"]
    required = ({"initial", "unchanged", "first", "last", "page", "xref", "dependency", "undo"}
                if key == "thu-dissertation" else {"initial", "unchanged", "body", "undo"})
    if set(states) != required or states["undo"]["final_sha256"] != states["initial"]["final_sha256"]:
        raise ValueError("incomplete edit history or failed undo")
    case = bench.catalog("full")[key]
    steps = [(t["after"], t["name"], t.get("stem", Path(case["main"]).stem))
             for t in case.get("tools", [])]
    for label, state in states.items():
        cost = state["prepare"]
        if (cost["hit"] != (label != "initial") or sum(cost["breakdown_ns"].values()) != cost["elapsed_ns"]
                or len(state["passes"]) != case["passes"] or not state["convergence"]
                or any(p["exit"] or not p["xdv"] for p in state["passes"])
                or [(t["after"], *t["argv"]) for t in state["tools"]] != steps
                or any(t["exit"] for t in state["tools"])):
            raise ValueError(f"{key} {label}: inconsistent costs, tools or passes")
    first = states["initial"]["prepare"]
    info = first["audit"]
    profile = pre.PROFILES[PROFILES[key][1]]
    if (info["inputs"] != profile.inputs or pre.checksum(info["misses"]) != profile.misses
            or len(first["restored"]) != case["passes"]):
        raise ValueError("profile no longer matches the reviewed dependencies")
    hits = [state["prepare"] for state in states.values() if state["prepare"]["hit"]]
    return dict(states=len(states), passes=sum(len(state["passes"]) for state in states.values()),
                restored=summarize(first["restored"], read), format_bytes=first["format_bytes"],
                build_ns=first["elapsed_ns"], median_hit_ns=statistics.median(p["elapsed_ns"] for p in hits),
                hit_parts_ns={k: statistics.median(p["breakdown_ns"][k] for p in hits)
                              for k in hits[0]["breakdown_ns"]})


def report(paths, read):
    survey, timings, edits, controls, rechecks, sources = {}, {}, {}, {}, {}, {}
    identity = candidate = probe = before = None
    inputs, affinities = {}, {}
    for path in sorted(paths):
        run = load(path)
        env = run["environment"]
        group = (run["host"], env["engine_sha256"], env["format_sha256"], run["driver_sha256"],
                 run["baseline_sha256"], run["build"]["config_sha256"])
        if (not run["complete"] or not run["cases"] or not run["cpu_affinity"] or path.name in sources
                or identity not in (None, group)):
            raise ValueError(f"{path}: duplicate, incomplete or mismatched run")
        identity = group
        sources[path.name] = bench.digest(path)
        action = run["command"]
        if action != "survey":
            tools = run["tools"]["candidate"] if action == "controls" else run["tools"]
            if candidate is not None and candidate != tools:
                raise ValueError("candidate tools differ")
            candidate = tools
        if action == "controls":
            if before is not None and before != run["tools"]["before"]:
                raise ValueError("different control tools")
            before = run["tools"]["before"]
        if action in ("survey", "edits"):
            if probe not in (None, run["probe_sha256"]):
                raise ValueError("probe differs")
            probe = run["probe_sha256"]
        elif (action not in ("timing", "controls") or run["order"] != "AB/BA"
              or run["warmups"] != 1 or run["pairs"] != 6):
            raise ValueError("invalid timing protocol")
        for key, data in run["cases"].items():
            if action != "controls" and inputs.setdefault(key, data["inputs_sha256"]) != data["inputs_sha256"]:
                raise ValueError(f"{key}: different inputs across measurements")
            if action == "survey":
                dest = survey
                if set(data["states"]) != {"initial", "unchanged"}:
                    raise ValueError("missing survey state")
                result = {s: summarize(row["passes"], read) for s, row in data["states"].items()}
                if any(r["passes"] != bench.catalog("full")[key]["passes"] for r in result.values()):
                    raise ValueError("incomplete survey")
            elif action == "edits":
                dest = edits
                result = check_history(key, data, read)
            elif action == "timing":
                dest = timings.setdefault(run["pdf_policy"], {})
                result = score(data["samples"])
                if result != data["summary"]:
                    raise ValueError("incorrect timing summary")
            else:
                recheck = path.name.endswith("-recheck.json")
                dest = rechecks if recheck else controls
                affinities[key, recheck] = set(run["cpu_affinity"])
                result = {mode: control_score(row["samples"]) for mode, row in data.items()}
                if any(result[mode] != row["summary"] for mode, row in data.items()):
                    raise ValueError("incorrect control summary")
            if key in dest:
                raise ValueError(f"{key}: duplicate {action}")
            dest[key] = result
    if (set(survey) != set(CASES) or set(edits) != set(PROFILES) or set(timings) != {"every", "last"}
            or any(set(t) != set(PROFILES) for t in timings.values())
            or set(controls) != {"polyglot-math", "bibtex-citations", "ieee-paper"}):
        raise ValueError("incomplete phase 7 matrix")
    for key, modes in controls.items():
        if set(modes) != ({"last_plain"} if key == "ieee-paper" else {"last_plain", "preamble"}):
            raise ValueError("missing control")
    regressions = check_recheck_regressions(controls, rechecks, affinities, nested_modes=True)
    qualified = []
    for key, (_, profile) in PROFILES.items():
        for state in survey[key].values():
            expected = {"xcolor.sty:1462 special 0": state["passes"]} if key == "thu-dissertation" else {}
            if state["class_sites"] != expected:
                raise ValueError(f"{key}: unexpected class operations")
        if not regressions and all(t[key]["hit_gate"] for t in timings.values()):
            qualified.append(profile)
    return dict(sources=sources, tools=candidate, before=before, survey=survey, edits=edits, timing=timings,
                controls=controls, rechecks=rechecks, regressions=regressions, qualified=qualified)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reports", nargs="+", type=Path)
    p.add_argument("--traces", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p, "use a new output")
    with open_traces(args.traces) as read:
        result = report(args.reports, read)
    write(args.output, result)


if __name__ == "__main__":
    main()
