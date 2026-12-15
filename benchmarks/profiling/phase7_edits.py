"""Check original, split, precompiled and source-only histories with the same recipe."""

from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import shutil
import threading
import time
from unittest.mock import patch

from common import bench, load_tool_module, oracle_digest, strip_oracle
from phase7 import change_body, split_header
from phase7_audit import run
from phase6_history import history


def prepare(module, args, job, case, cache):
    """Time non-overlapping parts of the actual materialize() call."""
    times, volume = Counter(), Counter()
    active = False
    caller = threading.get_ident()

    def instrument(tag, fn):
        def wrapped(*params, **kw):
            nonlocal active
            if active:
                return fn(*params, **kw)
            active = True
            start = time.perf_counter_ns()
            try:
                return fn(*params, **kw)
            finally:
                times[tag] += time.perf_counter_ns() - start
                active = False
        return wrapped

    original = module.digest

    def digest(path):
        tag = "other_inputs"
        if path == args.format or path == Path(args.engine):
            tag = "engine_and_base"
        elif path.suffix == ".fmt":
            tag = "snapshot"
        volume[tag] += path.stat().st_size
        # A concurrent reader overlaps caller work. Charge its wait to
        # remaining, not its entire lifetime as a second wall-time span.
        if threading.get_ident() != caller:
            return original(path)
        return instrument(tag, original)(path)

    def audit(profile, files, header, stderr):
        result = check(profile, files, header, stderr)
        details.update(inputs=module.profile_inputs(files, header),
                       misses=module.profile_misses(stderr), files=len(files))
        return result

    check, details = module.check_profile, {}
    with ExitStack() as ctx:
        for name in ("font_state", "directory_state", "verify_load", "publish"):
            ctx.enter_context(patch.object(module, name, instrument(name, getattr(module, name))))
        ctx.enter_context(patch.object(module, "digest", digest))
        ctx.enter_context(patch.object(module, "check_profile", audit))
        start = time.perf_counter_ns()
        fmt, hit = module.materialize(args.engine, args.format, job / case["main"], job / "pre.json", cache)
        elapsed = time.perf_counter_ns() - start
    times["remaining"] = elapsed - sum(times.values())
    return fmt, dict(hit=hit, elapsed_ns=elapsed, breakdown_ns=dict(times),
                     hash_bytes=dict(volume), format_bytes=fmt.stat().st_size, audit=details)


def changes(case, source):
    if case["id"] == "thu-dissertation":
        for label, _, updates, _ in history(case, source):
            yield label, updates
    else:
        name = case["main"]
        original = (source / name).read_text()
        yield "initial", {}
        yield "unchanged", {}
        change_body(case, source)
        yield "body", {name: (source / name).read_text()}
        (source / name).write_text(original)
        yield "undo", {name: original}


def edits(case, args, root, reference):
    module = load_tool_module(args.tool, "reviewed")
    source, original, split, cached, cache = [root / name for name in
                                               ("source", "original", "split", "cached", "formats")]
    source.mkdir()
    digest = bench.prepare(case, source)
    if digest != reference["inputs_sha256"]:
        raise ValueError("source changed")
    for job in (original, split):
        shutil.copytree(source, job)
    split_header(case, split)
    shutil.copytree(split, cached)
    clean_source = root / "clean-source"
    shutil.copytree(source, clean_source)
    results = {}
    for label, updates in changes(case, source):
        for path, content in updates.items():
            for job in (clean_source, original, split, cached):
                if path == case["main"] and job in (split, cached):
                    # Only the exam body changes in the main file. Retain
                    # the same explicit split and the original line numbers.
                    (job / path).write_text(content)
                    split_header(case, job)
                else:
                    (job / path).write_text(content)
        fmt, cost = prepare(module, args, cached, case, cache)
        if cost["hit"] != (label != "initial"):
            raise ValueError(f"{label}: unexpected cache state {cost}")
        baseline, _, _ = run(case, args, original, args.format, label, convergence=True)
        for name, job, version in (("split", split, args.format), ("cached", cached, fmt)):
            actual, _, _ = run(case, args, job, version, label, convergence=True)
            if actual != baseline:
                changed = [field for field in actual if actual[field] != baseline[field]]
                raise ValueError(f"{label} {name}: differing {changed}: {actual['passes']} vs {baseline['passes']}")
        clean = root / ("clean-" + label)
        shutil.copytree(clean_source, clean)
        rebuilt, _, _ = run(case, args, clean, args.format, label, pdf=True)
        if rebuilt["final"] != baseline["final"]:
            raise ValueError(f"{label}: changed output compared with a clean PDF build")
        if label in ("initial", "unchanged", "undo"):
            if baseline["final"]["pdf"] != strip_oracle(reference["oracle"]):
                raise ValueError("baseline changed")
        if label == "initial":
            # Use the exact same snapshot with the diagnostic interpreter in
            # a fresh history. Do not add probe overhead to preparation time.
            probe = root / "probe"
            shutil.copytree(clean_source, probe)
            split_header(case, probe)
            traces = args.output.parent / "traces"
            traces.mkdir(exist_ok=True)
            traced, rows, _ = run(case, args, probe, fmt, "restored", traces, convergence=True)
            if traced != baseline:
                raise ValueError("restored trace did not match the original")
            cost["restored"] = rows
        results[label] = dict(prepare=cost, passes=baseline["passes"], tools=baseline["tools"],
                              convergence=baseline["convergence"], final_sha256=oracle_digest(baseline["final"]),
                              pages=baseline["final"]["pdf"]["pages"])
        print(case["id"], label, cost["hit"], cost["elapsed_ns"]/1e9, flush=True)
    return dict(inputs_sha256=digest, states=results)
