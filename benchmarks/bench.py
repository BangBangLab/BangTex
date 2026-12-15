"""Run trusted XeLaTeX workloads serially and compare timing and output."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile

from execution import execute, FIXED_ENV, Failure
import stress
import workflow
from oracle import OracleError, fingerprint
from upstream.prepare import prepare as prepare_upstream


ROOT = Path(__file__).resolve().parent


PROFILES = ("legacy", "quick", "full", "stress")
QUICK = {"startup-page", "token-scope", "stream-order", "output-feedback", "shaping-isolation"}


def catalog(profile="legacy", seed=20261213):
    if profile == "stress":
        return {c["id"]: c for c in stress.catalog(seed)}
    result = {}
    suites = ["synthetic", "upstream"]
    if profile != "legacy":
        suites += ["regression", "complex"]
    for suite in suites:
        for case in json.loads((ROOT / suite / "cases.json").read_text()):
            key = case["id"]
            if key in result:
                raise ValueError(f"duplicate case: {key}")
            if profile != "quick" or key in QUICK or case.get("quick"):
                result[key] = {**case, "suite": suite}
    return result


def select(cases, ids):
    if not ids:
        return cases
    unknown = set(ids) - cases.keys()
    if unknown:
        raise ValueError(f"unknown case(s): {', '.join(sorted(unknown))}")
    return {key: cases[key] for key in dict.fromkeys(ids)}


DIGEST_CHUNK = 1024 * 1024


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(DIGEST_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def json_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def prepare(case, dest):
    if case["suite"] == "stress":
        stress.prepare(case, dest)
    elif "source_dir" in case:
        prepare_upstream(case, dest)
    else:
        shutil.copytree(ROOT / case["suite"] / case["id"], dest, dirs_exist_ok=True)
    for resource, sha in case.get("resources", {}).items():
        match = subprocess.run(["kpsewhich", resource], capture_output=True, text=True)
        if match.returncode or not match.stdout.strip():
            raise Failure("missing_dependency", f"missing {resource}")
        original = Path(match.stdout.strip())
        if digest(original) != sha:
            raise ValueError(f"resource hash mismatch for {resource}")
        shutil.copyfile(original, dest / resource)
    for alias, name in case.get("aliases", {}).items():
        if (dest / alias).exists():
            raise Failure("missing_dependency", f"{alias} requires a case-sensitive filesystem")
        shutil.copyfile(dest / name, dest / alias)
    if case.get("all_bytes"):
        (dest / "binary.dat").write_bytes(bytes(range(256)))
    if not (dest / case["main"]).is_file():
        raise ValueError(f"missing main source: {case['main']}")
    files = {str(p.relative_to(dest)): digest(p) for p in dest.rglob("*") if p.is_file()}
    return json_digest([case, files])


def executable(name):
    path = shutil.which(name)
    if not path:
        raise ValueError(f"executable not found: {name}")
    # Keep symlink basename: TeX uses argv[0] when choosing a format.
    return os.path.abspath(path)


def command_text(cmd):
    return subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True,
                                   env={**os.environ, **FIXED_ENV}).strip()


def environment(engine, fmt, cases):
    tools = {"engine": command_text([engine, "--version"])}
    for name, command in (("driver", "xdvipdfmx"), ("renderer", "pdftoppm"),
                          ("pdfinfo", "pdfinfo"), ("pdftotext", "pdftotext"),
                          ("pdftohtml", "pdftohtml")):
        if shutil.which(command):
            flag = "--version" if command == "xdvipdfmx" else "-v"
            tools[name] = command_text([command, flag]).splitlines()[0]
    for tool in sorted({task["name"] for c in cases.values() for task in workflow.tools(c)}):
        if shutil.which(tool):
            # MakeIndex has no portable version flag.
            tools[tool] = (digest(Path(shutil.which(tool))) if tool == "makeindex" else
                           command_text([tool, "--version"]).splitlines()[0])
    fonts = subprocess.check_output(
        ["fc-list", "--format=%{file}:%{index}:%{family}:%{style}\\n"],
        stderr=subprocess.PIPE, text=True, env={**os.environ, **FIXED_ENV}).strip()
    cpu = platform.machine()
    if Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    return {"engine_path": engine, "engine_sha256": digest(Path(engine)),
            "format_path": str(fmt), "format_sha256": digest(fmt), "tools": tools,
            "cpu": cpu, "logical_cpus": os.cpu_count(), "platform": platform.platform(),
            "font_inventory_sha256": hashlib.sha256(
                "\n".join(sorted(fonts.splitlines())).encode()).hexdigest(),
            "fixed_env": FIXED_ENV,
            "font_probe_options": {k: os.environ.get(k) for k in
                                   ("XETEX_CACHE_FAILED_TFM", "BANGTEX_PROBE_INSTALLED_TFM_ONLY")}}


def timed(argv, cwd, timeout):
    return execute(argv, cwd, timeout).seconds


def compile_once(case, work, args, engine, fmt):
    return workflow.recipe(case, work, args, engine, fmt, execute)


def differences(left, right):
    parts = []
    for key in ("schema", "raster_dpi", "pages"):
        if left[key] != right[key]:
            parts.append(key)
    for n, (a, b) in enumerate(zip(left["page_fingerprints"], right["page_fingerprints"]), 1):
        changes = [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)]
        if changes:
            parts.append(f"page {n} ({', '.join(sorted(changes))})")
    for name in sorted(left["sidecars"].keys() | right["sidecars"].keys()):
        if left["sidecars"].get(name) != right["sidecars"].get(name):
            parts.append(name)
    for key in ("rounds", "edits"):
        a, b = left.get(key, []), right.get(key, [])
        if len(a) != len(b):
            parts.append(f"{key} count {len(a)} -> {len(b)}")
        for n, (x, y) in enumerate(zip(a, b), 1):
            if x != y:
                for field in sorted(x.keys() | y.keys()):
                    if x.get(field) != y.get(field):
                        msg = f"{key} {n} {field}"
                        if field == "files":
                            msg += " " + ", ".join(k for k in sorted(x[field].keys() | y[field].keys())
                                                   if x[field].get(k) != y[field].get(k))
                        parts.append(msg)
    if left.get("links") != right.get("links"):
        a, b = left.get("links", []), right.get("links", [])
        for i in range(max(len(a), len(b))):
            if a[i:i+1] != b[i:i+1]:
                parts.append(f"link (page, label, target) {a[i:i+1]} -> {b[i:i+1]}")
                break
    return parts


def measure(case, args, engine, fmt):
    samples = []
    reference = None
    stable_at = None
    with tempfile.TemporaryDirectory(prefix="xetex-bench-") as tmp:
        source = Path(tmp) / "inputs"
        source.mkdir()
        inputs = prepare(case, source)
        for i in range(args.warmups + args.repeats):
            # A stable job directory also avoids embedding a different path per pass.
            work = Path(tmp) / "job"
            shutil.copytree(source, work)
            try:
                sample, pdf = compile_once(case, work, args, engine, fmt)
                if "rounds" in sample:
                    observed = workflow.observe(case, sample, pdf)
                else:
                    observed = fingerprint(pdf, case)
                if case.get("edits"):
                    sample["edits"] = workflow.edited(case, source, work, args, engine, fmt,
                                                      execute, observed)
                if reference is None:
                    reference = observed
                    stable_at = sample.get("converged_at")
                elif sample.get("converged_at") != stable_at:
                    raise Failure("unstable", "number of passes to convergence changed")
                elif reference != observed:
                    raise Failure("unstable", "nondeterministic output: " + "; ".join(differences(reference, observed)))
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                if hasattr(args, "output"):
                    target = (args.artifacts or args.output.with_suffix(".failures")) / case["id"]
                    shutil.copytree(Path(tmp), target)
                    (target / "failure.txt").write_text(f"sample {i + 1}: {error}\n")
                    if case["suite"] == "stress":
                        def reproduces(job):
                            try:
                                trial, pdf = compile_once(case, job, args, engine, fmt)
                                workflow.observe(case, trial, pdf)
                            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                                return (type(exc) == type(error) and
                                        str(exc).splitlines()[0] == str(error).splitlines()[0])
                            return False
                        stress.reduce_failure(source, target / "inputs", reproduces)
                raise
            if getattr(args, "artifacts", None) and i == args.warmups + args.repeats - 1:
                shutil.copytree(work, args.artifacts / case["id"])
            if i >= args.warmups:
                samples.append(sample)
            shutil.rmtree(work)
    return {"inputs_sha256": inputs, "suite": case["suite"], "passes": case["passes"],
            "samples": samples, "median_s": statistics.median(s["total_s"] for s in samples),
            "stdev_s": statistics.pstdev(s["total_s"] for s in samples),
            "peak_kib": max(s.get("peak_kib", 0) for s in samples),
            "oracle": reference}


def run(args):
    if min(args.repeats, args.timeout) < 1 or args.warmups < 0:
        raise ValueError("repeats and timeout must be positive; warmups cannot be negative")
    if args.output.exists():
        raise ValueError(f"output already exists: {args.output}; choose a new report path")
    cases = select({k: c for k, c in catalog(args.profile, args.seed).items()
                    if args.suite == "all" or args.suite == c["suite"]}, args.case)
    if not cases:
        raise ValueError("no cases in the selected profile and suite")
    engine = executable(args.engine)
    fmt = args.format or Path(command_text(["kpsewhich", "-engine=xetex", "-progname=xelatex",
                                            "xelatex.fmt"]))
    fmt = fmt.resolve(strict=True)
    report = {"schema": 2, "profile": args.profile, "seed": args.seed,
              "check_convergence": args.check_convergence, "status": {}, "mode": args.mode,
              "warmups": args.warmups, "repeats": args.repeats,
              "environment": environment(engine, fmt, cases), "cases": {}, "errors": {}}
    if not args.artifacts and args.output.with_suffix(".failures").exists():
        raise ValueError("failure directory already exists; choose a new report path")
    if args.artifacts:
        args.artifacts.mkdir(parents=True, exist_ok=False)
    for key, case in cases.items():
        try:
            required = {"pdfinfo", "pdftotext", "pdftoppm", "xdvipdfmx"}
            required.update(task["name"] for task in workflow.tools(case))
            if "links" in case:
                required.add("pdftohtml")
            for tool in sorted(required):
                if not shutil.which(tool):
                    raise Failure("missing_dependency", f"missing {tool}")
            result = measure(case, args, engine, fmt)
            report["status"][key] = "pass"
            report["cases"][key] = result
            print(f"{key:26} {result['oracle']['pages']:3d} pages   {result['median_s']:7.3f} s", flush=True)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            category = "invalid_input"
            if isinstance(exc, Failure):
                category = exc.category
            elif isinstance(exc, OracleError):
                category = "difference"
            elif isinstance(exc, FileNotFoundError):
                category = "missing_dependency"
            elif isinstance(exc, subprocess.TimeoutExpired):
                category = "timeout"
            report["status"][key] = category
            report["errors"][key] = str(exc)
            target = (args.artifacts or args.output.with_suffix(".failures")) / key
            target.mkdir(parents=True, exist_ok=True)
            (target / "reproduce.json").write_text(json.dumps({
                "case": case, "category": category, "reason": str(exc),
                "environment": report["environment"], "mode": args.mode,
                "warmups": args.warmups, "repeats": args.repeats, "timeout": args.timeout,
                "check_convergence": args.check_convergence
            }, indent=2) + "\n")
            print(f"{category.upper()} {key}: {exc}", file=sys.stderr, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, ensure_ascii=False)
        out.write("\n")
    return int(bool(report["errors"]))


def compare(args):
    base, candidate = (json.loads(p.read_text()) for p in (args.baseline, args.candidate))
    if any(r["schema"] not in (1, 2) or
           (r["errors"] and (not args.case or set(args.case) & r["errors"].keys()))
           for r in (base, candidate)):
        raise ValueError("report has failures or an unsupported schema")
    if not args.case and base["cases"].keys() != candidate["cases"].keys():
        raise ValueError("case sets differ; use --case for an explicit subset")
    left, right = (select(r["cases"], args.case) for r in (base, candidate))
    if base["mode"] != candidate["mode"]:
        raise ValueError("different timing protocols (pdf vs split)")
    for key in ("cpu", "platform", "font_inventory_sha256", "format_sha256", "tools"):
        a, b = (r["environment"][key] for r in (base, candidate))
        if key == "tools":
            # A subset without a bibliography does not probe BibTeX.
            common = (a.keys() & b.keys()) - {"engine"}
            a, b = ({k: t[k] for k in common} for t in (a, b))
        if a != b:
            print(f"WARNING: environment differs: {key}", file=sys.stderr)
    failed = False
    for key, a in left.items():
        b = right[key]
        if a["inputs_sha256"] != b["inputs_sha256"]:
            raise ValueError(f"{key}: source or recipe changed; not comparable")
        diff = differences(a["oracle"], b["oracle"])
        if base.get("check_convergence") and candidate.get("check_convergence"):
            counts = [r["samples"][0].get("converged_at") for r in (a, b)]
            if counts[0] != counts[1]:
                diff.append(f"convergence pass {counts[0]} -> {counts[1]}")
        failed |= bool(diff)
        print(f"{key:26} {a['median_s']:.3f} -> {b['median_s']:.3f} s   "
              f"{a['median_s']/b['median_s']:.2f}x   "
              + ("DIFF: " + "; ".join(diff) if diff else "MATCH"))
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="show workloads without requiring a TeX installation")
    p = sub.add_parser("run")
    for cmd in [p, listing]:
        cmd.add_argument("--profile", choices=PROFILES, default="legacy")
        cmd.add_argument("--seed", type=int, default=20261213)
    p.add_argument("--check-convergence", action="store_true")
    p.add_argument("--suite", choices=["all", "upstream", "synthetic", "complex",
                                       "regression", "stress"], default="all")
    p.add_argument("--case", action="append", help="exact case ID; repeatable")
    p.add_argument("--engine", default="xelatex")
    p.add_argument("--format", type=Path, help="compatible compiled XeLaTeX .fmt")
    p.add_argument("--mode", choices=["pdf", "split"], default="pdf")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--warmups", type=int, default=1)
    p.add_argument("--timeout", type=int, default=180, help="seconds per subprocess")
    p.add_argument("--artifacts", type=Path, help="new directory for final or failed job files")
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("compare")
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--case", action="append")
    args = parser.parse_args()
    if args.command == "list":
        for key, case in catalog(args.profile, args.seed).items():
            print(f"{key:26} {case['suite']:10} {case['passes']} pass   {case['description']}")
        return 0
    return run(args) if args.command == "run" else compare(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        sys.exit(str(e))
