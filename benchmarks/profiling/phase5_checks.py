"""Run the Phase 0 oracle and combine complete, separately scored Phase 5 runs."""

import itertools
import os
import subprocess
import sys

from phase5 import FACTORS, HOLDOUT, PROJECTS, LIMITED, bench, load, materialize, metadata, score, write
from phase4_workflow import summary as workflow_summary


def variants():
    for fast, prefetch, plain in itertools.product((True, False), (False, True), (False, True)):
        name = "-".join(k for k, enabled in (("original", not fast), ("plain", plain),
                                             ("prefetch", prefetch)) if enabled)
        yield name or "default", {"BANGTEX_FAST_LSR": str(int(fast)),
                                  "BANGTEX_FMT_PREFETCH": str(int(prefetch))}, plain


def verify(path, reference, profile, engine_hash, format_hash):
    candidate = load(path)
    for data in (candidate, reference):
        if (data["errors"] or data["profile"] != profile or not data["check_convergence"]
                or data["mode"] != "pdf" or data["seed"] != 20261213
                or data["cases"].keys() != bench.catalog(profile).keys()
                or data["status"] != dict.fromkeys(data["cases"], "pass")):
            raise ValueError(f"{profile}: incomplete or failed regression")
    env = candidate["environment"]
    if env["engine_sha256"] != engine_hash or env["format_sha256"] != format_hash:
        raise ValueError(f"{path}: wrong executable or format")
    for key in ("font_inventory_sha256", "fixed_env", "font_probe_options"):
        if env[key] != reference["environment"][key]:
            raise ValueError(f"{path}: different {key}")
    n = 2 if profile == "stress" else 1
    for key, run in candidate["cases"].items():
        ref = reference["cases"][key]
        if (len(run["samples"]) != n or run["inputs_sha256"] != ref["inputs_sha256"]
                or run["oracle"] != ref["oracle"] or any(
                    s.get("converged_at") != ref["samples"][0].get("converged_at") for s in run["samples"])):
            raise ValueError(f"{path}: {key} inputs, output or convergence mismatch")
    return dict(matched=len(candidate["cases"]), repeats=n, sha256=bench.digest(path),
                pages=sum(r["oracle"]["pages"] for r in candidate["cases"].values()))


def matrix(args):
    report, base = metadata(args, bench.catalog("full"))
    if report["build"].get("bangtex_cv_fmt_prefetch") != "yes":
        raise ValueError("this matrix needs a prefetch-enabled build")
    if not base["check_convergence"]:
        raise ValueError("reference must include convergence")
    profiles = ("quick",) if args.quick_only else ("quick", "full", "stress")
    args.check_dir.mkdir(exist_ok=True, parents=True)
    references = {p: args.reference_dir / (p + ".json") for p in profiles}
    if not args.quick_only and bench.digest(references["full"]) != report["baseline_sha256"]:
        raise ValueError("use the same full baseline for all operations")
    report["reference"] = {k: bench.digest(v) for k, v in references.items()}
    report["quick_only"] = args.quick_only
    for name, flags, plain in variants():
        if args.quick_only and name != "prefetch":
            continue
        fmt = materialize(args.format, args.check_dir / "cache") if plain else args.format
        fmt_hash = bench.digest(fmt)
        meta_path = args.check_dir / (name + "-env.json")
        if args.verify_existing:
            meta = load(meta_path)
            if meta["flags"] != flags or not meta["affinity"]:
                raise ValueError(f"{name}: saved configuration differs")
        else:
            meta = dict(flags=flags, affinity=report["cpu_affinity"])
            if meta_path.exists():
                raise ValueError("use a fresh --check-dir")
            write(meta_path, meta)
        row = dict(flags=flags, affinity=meta["affinity"], format_sha256=fmt_hash, profiles={})
        for profile in profiles:
            path = args.check_dir / f"{name}-{profile}.json"
            if not args.verify_existing:
                subprocess.run([sys.executable, "-B", bench.__file__, "run", "--engine", args.engine,
                                "--format", fmt, "--profile", profile, "--seed", "20261213",
                                "--check-convergence", "--warmups", "0", "--repeats",
                                "2" if profile == "stress" else "1", "--output", path],
                               env={**os.environ, **flags}, check=True)
            row["profiles"][profile] = verify(path, load(references[profile]), profile,
                                               report["environment"]["engine_sha256"], fmt_hash)
        report["cases"][name] = row
        write(args.output, report)
    return report


def merge(paths):
    """Keep each AB/BA pair intact. Never pool times or wins across hosts."""
    groups, runs, seen = {}, [], set()
    for path in paths:
        data = load(path)
        digest = bench.digest(path)
        if (data.get("schema") != 1 or not data.get("complete") or not data.get("cases")
                or data["command"] not in ("matrix", "timing", "edits") or digest in seen):
            raise ValueError(f"{path}: duplicate, incomplete or unknown report")
        seen.add(digest)
        env = data["environment"]
        cpus = data["cpu_affinity"]
        item = dict(host=data["host"], source=path.name, sha256=digest, command=data["command"],
                    engine=env["engine_sha256"], cpu_affinity=cpus, cpu=env["cpu"],
                    compiler=data["build"]["CC_version"], cases=list(data["cases"]))
        runs.append(item)
        if data["command"] != "timing":
            continue
        item.update(factor=data["factor"], residency=data["residency"], recheck=data["recheck"])
        if data["pairs"] != 6 or data["warmups"] != 1 or data["order"] != "forward/reverse":
            raise ValueError(f"{path}: incompatible pairing protocol")
        if data["factor"] == "workflow":
            item["workflow"] = {}
            for key, result in data["cases"].items():
                samples = result["samples"]
                if any(len(v) != 6 for v in samples.values()):
                    raise ValueError(f"{path}: incomplete workflow")
                item["workflow"][key] = workflow_summary(samples)
            continue
        expected = ("original", "default", "prefetch", "plain") if data["factor"] == "all" else (
            FACTORS[data["factor"]])
        if (tuple(data["variants"]) != expected or data["residency"] not in ("cold", "warm")
                or not cpus or len(set(cpus)) != len(cpus)):
            raise ValueError(f"{path}: invalid conditions")
        identity = (data["host"], env["cpu"], env["platform"], env["engine_sha256"],
                    data["build"]["config_sha256"], data["driver_sha256"], data["baseline_sha256"],
                    data["residency"], len(cpus), data["factor"], data["recheck"])
        group = groups.setdefault(identity, dict(host=data["host"], engine=env["engine_sha256"],
                                  compiler=item["compiler"], cores=len(cpus), factor=data["factor"],
                                  residency=data["residency"], recheck=data["recheck"], comparisons={}))
        for key, result in data["cases"].items():
            if list(result["samples"]) != data["variants"]:
                raise ValueError(f"{path}: unexpected variants")
            for label, samples in result["samples"].items():
                for sample in samples:
                    checks = [sample["pages_before"]]
                    if data["residency"] == "cold" and label == "plain":
                        checks.append(sample["plain_pages_before"])
                    for pages in checks:
                        if pages["pages"] <= 0 or pages["resident"] != (
                                0 if data["residency"] == "cold" else pages["pages"]):
                            raise ValueError(f"{path}: residency mismatch")
            for factor, diff in score(result["samples"]).items():
                cases = group["comparisons"].setdefault(factor, {})
                if key in cases:
                    raise ValueError(f"{path}: duplicate measurement {key} in one group")
                cases[key] = diff
    for group in groups.values():
        group["gate"] = {}
        for factor, cases in group["comparisons"].items():
            improved = [k for k in HOLDOUT if cases.get(k, {}).get("faster")]
            regressions = [k for k, v in cases.items() if v["recheck"]]
            coverage = ("full" if set(PROJECTS + HOLDOUT) <= cases.keys() else
                        "limited" if set(LIMITED) <= cases.keys() else "subset")
            group["gate"][factor] = dict(coverage=coverage, improved=improved,
                                         investigate=regressions,
                                         passed=coverage != "subset" and not group["recheck"]
                                         and len(improved) >= 2 and not regressions)
    return dict(schema=1, command="report", runs=runs, groups=list(groups.values()))
