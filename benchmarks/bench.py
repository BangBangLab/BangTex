"""Run trusted XeLaTeX workloads serially and compare timing and output."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from oracle import fingerprint
from upstream.prepare import prepare as prepare_upstream


ROOT = Path(__file__).resolve().parent
FIXED_ENV = {"SOURCE_DATE_EPOCH": "1609459200", "FORCE_SOURCE_DATE": "1",
             "TZ": "UTC", "LC_ALL": "C"}


def catalog():
    result = {}
    for suite in ("synthetic", "upstream"):
        for case in json.loads((ROOT / suite / "cases.json").read_text()):
            key = case["id"]
            if key in result:
                raise ValueError(f"duplicate case: {key}")
            result[key] = {**case, "suite": suite}
    return result


def select(cases, ids):
    if not ids:
        return cases
    unknown = set(ids) - cases.keys()
    if unknown:
        raise ValueError(f"unknown case(s): {', '.join(sorted(unknown))}")
    return {key: cases[key] for key in dict.fromkeys(ids)}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(case, dest):
    if case["suite"] == "upstream":
        prepare_upstream(case, dest)
    else:
        shutil.copytree(ROOT / "synthetic" / case["id"], dest, dirs_exist_ok=True)
    if not (dest / case["main"]).is_file():
        raise ValueError(f"missing main source: {case['main']}")
    files = {str(p.relative_to(dest)): digest(p) for p in dest.rglob("*") if p.is_file()}
    payload = json.dumps([case, files], sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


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
    tools = {"engine": command_text([engine, "--version"]),
             "driver": command_text(["xdvipdfmx", "--version"]).splitlines()[0],
             "renderer": command_text(["pdftoppm", "-v"]).splitlines()[0],
             "pdfinfo": command_text(["pdfinfo", "-v"]).splitlines()[0],
             "pdftotext": command_text(["pdftotext", "-v"]).splitlines()[0]}
    if any("bibtex_after_pass" in c for c in cases.values()):
        tools["bibtex"] = command_text(["bibtex", "--version"]).splitlines()[0]
    fonts = command_text(["fc-list", "--format=%{file}:%{index}:%{family}:%{style}\\n"])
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
    started = time.perf_counter()
    proc = subprocess.run(argv, cwd=cwd, env={**os.environ, **FIXED_ENV},
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    elapsed = time.perf_counter() - started
    if proc.returncode:
        tail = proc.stdout[-3600:].decode(errors="replace")
        raise ValueError(f"{Path(argv[0]).name} exited {proc.returncode}:\n{tail}")
    return elapsed


def compile_once(case, work, args, engine, fmt):
    stem = Path(case["main"]).stem
    flags = ["-progname=xelatex", f"-fmt={fmt}", "-interaction=nonstopmode",
             "-file-line-error", "-halt-on-error", "-no-shell-escape"]
    sample = {"tex_s": [], "driver_s": [], "bibtex_s": []}
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    for pass_no in range(1, case["passes"] + 1):
        split = args.mode == "split"
        argv = [engine, *flags, *(["-no-pdf"] if split else []), case["main"]]
        sample["tex_s"].append(timed(argv, work, args.timeout))
        if split:
            sample["driver_s"].append(timed(
                ["xdvipdfmx", "-q", "-E", "-o", stem + ".pdf", stem + ".xdv"], work, args.timeout))
        if pass_no == case.get("bibtex_after_pass"):
            sample["bibtex_s"].append(timed(["bibtex", stem], work, args.timeout))
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    sample["total_s"] = sum(sample["tex_s"] + sample["driver_s"] + sample["bibtex_s"])
    sample["cpu_user_s"] = after.ru_utime - before.ru_utime
    sample["cpu_system_s"] = after.ru_stime - before.ru_stime
    return sample, work / (stem + ".pdf")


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
    return parts


def measure(case, args, engine, fmt):
    samples = []
    reference = None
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
                observed = fingerprint(pdf, case)
                if reference is None:
                    reference = observed
                elif reference != observed:
                    raise ValueError("nondeterministic output: " + "; ".join(differences(reference, observed)))
            finally:
                if getattr(args, "artifacts", None) and (
                        sys.exc_info()[0] is not None or i == args.warmups + args.repeats - 1):
                    shutil.copytree(work, args.artifacts / case["id"])
            if i >= args.warmups:
                samples.append(sample)
            shutil.rmtree(work)
    return {"inputs_sha256": inputs, "suite": case["suite"], "passes": case["passes"],
            "samples": samples, "median_s": statistics.median(s["total_s"] for s in samples),
            "oracle": reference}


def run(args):
    if min(args.repeats, args.timeout) < 1 or args.warmups < 0:
        raise ValueError("repeats and timeout must be positive; warmups cannot be negative")
    if args.output.exists():
        raise ValueError(f"output already exists: {args.output}; choose a new report path")
    cases = select({k: c for k, c in catalog().items()
                    if args.suite == "all" or args.suite == c["suite"]}, args.case)
    engine = executable(args.engine)
    fmt = args.format or Path(command_text(["kpsewhich", "-engine=xetex", "-progname=xelatex",
                                            "xelatex.fmt"]))
    fmt = fmt.resolve(strict=True)
    report = {"schema": 1, "mode": args.mode, "warmups": args.warmups, "repeats": args.repeats,
              "environment": environment(engine, fmt, cases), "cases": {}, "errors": {}}
    if args.artifacts:
        args.artifacts.mkdir(parents=True, exist_ok=False)
    for key, case in cases.items():
        try:
            result = measure(case, args, engine, fmt)
            report["cases"][key] = result
            print(f"{key:26} {result['oracle']['pages']:3d} pages   {result['median_s']:7.3f} s", flush=True)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            report["errors"][key] = str(exc)
            print(f"FAIL {key}: {exc}", file=sys.stderr, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, ensure_ascii=False)
        out.write("\n")
    return int(bool(report["errors"]))


def compare(args):
    base, candidate = (json.loads(p.read_text()) for p in (args.baseline, args.candidate))
    if any(r["schema"] != 1 or r["errors"] for r in (base, candidate)):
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
        failed |= bool(diff)
        print(f"{key:26} {a['median_s']:.3f} -> {b['median_s']:.3f} s   "
              f"{a['median_s']/b['median_s']:.2f}x   "
              + ("DIFF: " + "; ".join(diff) if diff else "MATCH"))
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="show workloads without requiring a TeX installation")
    p = sub.add_parser("run")
    p.add_argument("--suite", choices=["all", "upstream", "synthetic"], default="all")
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
        for key, case in catalog().items():
            print(f"{key:26} {case['suite']:10} {case['passes']} pass   {case['description']}")
        return 0
    return run(args) if args.command == "run" else compare(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        sys.exit(str(e))
