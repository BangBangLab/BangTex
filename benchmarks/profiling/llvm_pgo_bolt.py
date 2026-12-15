"""Build and evaluate Clang + ThinLTO + full-engine IR PGO + LLVM BOLT variants."""

import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from common import (REPO_ROOT, bench, comparison, execution, load_json,
                    metrics, oracle, paired_trials, require_new_output,
                    reset_bangtex_env, strip_oracle, validate_baseline,
                    workflow, write_json_atomic)
import pgo


TRAIN = pgo.TRAIN
HOLDOUT = pgo.HOLDOUT
ABLATION_CASES = (
    "chess-lecture",
    "exam-table",
    "startup-page",
    "thu-dissertation",
    "beamer-conference",
    "indexed-handbook",
    "polyglot-math",
    "ams-guide",
    "ieee-paper",
)

# Minimal compatibility flags for ancient bundled TeX Live 2015/2016 C/C++ code under Clang 18.
CLANG_C_COMPAT = (
    "-fcommon",
    "-Wno-parentheses-equality",
    "-Wno-implicit-function-declaration",
    "-Wno-int-conversion",
    "-Wno-incompatible-function-pointer-types",
)
CLANG_CXX_COMPAT = (
    "-std=gnu++11",
    "-Wno-register",
    "-Wno-narrowing",
    "-Wno-reserved-user-defined-literal",
)


def write_wrapper(path, real_tool, compile_flags, link_flags):
    """Create a compiler wrapper so old libtool cannot strip LTO/LLD/PGO/BOLT flags."""
    # Note: skip instrumentation/reloc/LTO flags during autotools conftest probes
    # to avoid unexpected configure failures when profiling or emitting relocs.
    c_str = " ".join(compile_flags)
    l_str = " ".join(link_flags)
    script = f"""#!/usr/bin/env bash
is_probe=0
is_compile_only=0
for arg in "$@"; do
  case "$arg" in
    *conftest*|*ztest*|-v|--version|-print-*|-dump*) is_probe=1 ;;
    -c|-E|-S|-M|-MM) is_compile_only=1 ;;
  esac
done
if [ "$is_probe" = "1" ]; then
  exec {real_tool} "$@"
elif [ "$is_compile_only" = "1" ]; then
  exec {real_tool} {c_str} "$@"
else
  exec {real_tool} {c_str} {l_str} "$@"
fi
"""
    path.write_text(script, encoding="ascii")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def run_logged(argv, *, cwd, env, log_path):
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as handle:
        subprocess.run(argv, cwd=cwd, env=env, stdout=handle,
                       stderr=subprocess.STDOUT, check=True)


def configure_and_build(stage_dir, *, clang, clangxx, lld, llvm_ar, llvm_ranlib,
                        llvm_nm, compile_extra, link_extra, arch_flags, jobs,
                        zlib_dir=None, opt_level="2"):
    stage_dir.mkdir(parents=True)
    obj = stage_dir / "obj"
    obj.mkdir()

    cc_wrap = stage_dir / "cc-wrap.sh"
    cxx_wrap = stage_dir / "cxx-wrap.sh"
    arch = [arch_flags] if arch_flags else []
    write_wrapper(cc_wrap, clang, [*arch, *compile_extra], [f"-fuse-ld={lld}", *link_extra])
    write_wrapper(cxx_wrap, clangxx, [*arch, *compile_extra], [f"-fuse-ld={lld}", *link_extra])

    env = dict(os.environ)
    # Prevent build-time Web2C generators (otangle, tie, web2c, makecpool) from emitting profraw.
    env["LLVM_PROFILE_FILE"] = "/dev/null"
    env["CC"] = str(cc_wrap)
    env["CXX"] = str(cxx_wrap)
    env["AR"] = llvm_ar
    env["RANLIB"] = llvm_ranlib
    env["NM"] = llvm_nm
    env["CFLAGS"] = " ".join([f"-O{opt_level}", "-g", *CLANG_C_COMPAT])
    env["CXXFLAGS"] = " ".join([f"-O{opt_level}", "-g", *CLANG_CXX_COMPAT])
    env["LDFLAGS"] = f"-fuse-ld={lld}"
    env["ac_cv_header_stdc"] = "yes"

    zlib_opts = ["--without-system-zlib"]
    if zlib_dir is not None:
        zlib_opts = [
            "--with-system-zlib",
            f"--with-zlib-includes={zlib_dir / 'include'}",
            f"--with-zlib-libdir={zlib_dir / 'lib'}",
        ]

    conf = [
        str(REPO_ROOT / "source/configure"),
        "--program-transform-name=s/^xetex$/bangtex/",
        "--enable-compiler-warnings=yes",
        "--disable-all-pkgs",
        "--disable-shared",
        "--enable-largefile",
        "--enable-silent-rules",
        "--enable-xetex",
        "--disable-ptex",
        "--without-system-ptexenc",
        "--without-system-kpathsea",
        "--without-mf-x-toolkit",
        "--without-x",
        "--without-system-poppler",
        "--without-system-freetype2",
        "--without-system-libpng",
        "--without-system-teckit",
        *zlib_opts,
        "--without-system-icu",
        "--without-system-graphite2",
        "--without-system-harfbuzz",
        f"CC={cc_wrap}",
        f"CXX={cxx_wrap}",
        f"AR={llvm_ar}",
        f"RANLIB={llvm_ranlib}",
        f"NM={llvm_nm}",
    ]
    run_logged(conf, cwd=obj, env=env, log_path=stage_dir / "configure.log")
    run_logged(["make", f"-j{jobs}"], cwd=obj, env=env, log_path=stage_dir / "make-top.log")
    run_logged(["make", f"-j{jobs}", "-C", "texk/kpathsea", "libkpathsea.la"],
               cwd=obj, env=env, log_path=stage_dir / "make-kpse.log")
    run_logged(["make", f"-j{jobs}", "-C", "texk/web2c/web2c"],
               cwd=obj, env=env, log_path=stage_dir / "make-web2c.log")
    run_logged(["make", f"-j{jobs}", "-C", "texk/web2c", "xetex"],
               cwd=obj, env=env, log_path=stage_dir / "make-xetex.log")
    raw = obj / "texk/web2c/xetex"
    if not raw.is_file():
        raise ValueError(f"missing built binary: {raw}")
    return raw


def run_training_suite(exe, fmt, cases, refs, *, env_extra=None, timeout=360):
    old = {k: os.environ.get(k) for k in (env_extra or {})}
    try:
        for k, v in (env_extra or {}).items():
            os.environ[k] = v
        trained = {}
        for key in TRAIN:
            print(f"  training {key} with {Path(exe).name}...", flush=True)
            pgo.trial(cases[key], str(exe), fmt, refs[key], [], timeout)
            trained[key] = refs[key]["inputs_sha256"]
        return trained
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def build_all(args, cases, refs):
    work = args.work
    if work.exists():
        raise ValueError("--work must be a new directory")
    work.mkdir(parents=True)
    driver = bench.executable("xdvipdfmx")

    tools = dict(
        clang=bench.executable(args.clang),
        clangxx=bench.executable(args.clangxx),
        lld=bench.executable(args.lld),
        llvm_ar=bench.executable(args.llvm_ar),
        llvm_ranlib=bench.executable(args.llvm_ranlib),
        llvm_nm=bench.executable(args.llvm_nm),
        llvm_profdata=bench.executable(args.llvm_profdata),
        llvm_bolt=str(Path(bench.executable(args.llvm_bolt)).resolve()),
        merge_fdata=bench.executable(args.merge_fdata),
        llvm_strip=bench.executable(args.llvm_strip),
    )

    def place_binary(src, name, *, do_strip=True):
        dst_dir = work / "bins" / name
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / "bangtex"
        if do_strip:
            subprocess.run([tools["llvm_strip"], "--strip-all", "-o", str(dst), str(src)], check=True)
        else:
            shutil.copy2(src, dst)
        (dst_dir / "xdvipdfmx").symlink_to(driver)
        # Verify the placed binary runs cleanly (catches ELF/segment corruption early).
        subprocess.run([str(dst), "--version"], check=True, stdout=subprocess.DEVNULL)
        return dst

    common_kw = dict(
        clang=tools["clang"], clangxx=tools["clangxx"], lld=tools["lld"],
        llvm_ar=tools["llvm_ar"], llvm_ranlib=tools["llvm_ranlib"],
        llvm_nm=tools["llvm_nm"], arch_flags=args.arch_flags,
        jobs=args.jobs, zlib_dir=args.zlib_dir, opt_level=args.opt_level,
    )

    # Stage 1: Clang + ThinLTO baseline
    print("=== Stage 1: Clang + ThinLTO ===", flush=True)
    s1_raw = configure_and_build(
        work / "stage1-thinlto",
        compile_extra=["-flto=thin"],
        link_extra=["-flto=thin"],
        **common_kw,
    )
    bin_thinlto = place_binary(s1_raw, "clang-thinlto", do_strip=True)

    # Stage 2a: Full-engine IR PGO instrumentation build
    print("=== Stage 2a: Clang + ThinLTO + IR PGO generate ===", flush=True)
    pgo_raw_dir = work / "pgo-raw"
    pgo_raw_dir.mkdir()
    s2a_raw = configure_and_build(
        work / "stage2a-pgo-gen",
        compile_extra=["-flto=thin", f"-fprofile-generate={pgo_raw_dir}"],
        link_extra=["-flto=thin", f"-fprofile-generate={pgo_raw_dir}"],
        **common_kw,
    )
    bin_pgo_gen = place_binary(s2a_raw, "pgo-gen", do_strip=False)
    trained_pgo = run_training_suite(
        bin_pgo_gen, args.fmt, cases, refs,
        env_extra={"LLVM_PROFILE_FILE": str(pgo_raw_dir / "bangtex-%p-%m.profraw")},
    )
    profraws = sorted(pgo_raw_dir.glob("*.profraw"))
    if not profraws:
        raise ValueError("no .profraw files collected during Stage 2a training")
    merged_prof = work / "merged.profdata"
    subprocess.run([tools["llvm_profdata"], "merge", "-output", str(merged_prof),
                    *[str(p) for p in profraws]], check=True)

    # Stage 2b: Full-engine IR PGO use build (with --emit-relocs for BOLT)
    print("=== Stage 2b: Clang + ThinLTO + IR PGO use ===", flush=True)
    s2b_raw = configure_and_build(
        work / "stage2b-pgo-use",
        compile_extra=[
            "-flto=thin",
            f"-fprofile-use={merged_prof}",
            "-Wno-profile-instr-unprofiled",
            "-Wno-profile-instr-out-of-date",
        ],
        link_extra=[
            "-flto=thin",
            f"-fprofile-use={merged_prof}",
            "-Wl,--emit-relocs",
        ],
        **common_kw,
    )
    bin_pgo_unstripped = place_binary(s2b_raw, "pgo-unstripped", do_strip=False)
    bin_pgo = place_binary(s2b_raw, "clang-thinlto-pgo", do_strip=True)

    # Stage 3: LLVM BOLT (--instrument -> train -> optimize)
    print("=== Stage 3: LLVM BOLT --instrument & rewrite ===", flush=True)
    bolt_dir = work / "bolt"
    bolt_dir.mkdir()
    bolt_raw_dir = bolt_dir / "raw"
    bolt_raw_dir.mkdir()
    bolt_inst = bolt_dir / "bangtex.inst"
    (bolt_dir / "xdvipdfmx").symlink_to(driver)

    run_logged([
        tools["llvm_bolt"], str(bin_pgo_unstripped),
        "-o", str(bolt_inst),
        "--instrument",
        f"--instrumentation-file={bolt_raw_dir / 'bangtex.fdata'}",
        "--instrumentation-file-append-pid",
    ], cwd=bolt_dir, env=os.environ, log_path=bolt_dir / "bolt-instrument.log")

    trained_bolt = run_training_suite(bolt_inst, args.fmt, cases, refs, timeout=600)
    fdatas = sorted(bolt_raw_dir.glob("bangtex.fdata*"))
    if not fdatas:
        raise ValueError("no .fdata files collected during BOLT training")
    merged_fdata = bolt_dir / "merged.fdata"
    with merged_fdata.open("wb") as handle:
        subprocess.run([tools["merge_fdata"], *[str(p) for p in fdatas]],
                       stdout=handle, check=True)

    # Sanity-check hot interpreter functions appear in merged.fdata.
    fdata_text = merged_fdata.read_text(errors="ignore")
    hot_hits = {fn: (fn in fdata_text) for fn in ("getnext", "expand", "macrocall")}
    print("BOLT fdata hot symbol presence:", hot_hits, flush=True)

    bolt_opt_raw = bolt_dir / "bangtex.bolt.unstripped"
    run_logged([
        tools["llvm_bolt"], str(bin_pgo_unstripped),
        "-o", str(bolt_opt_raw),
        f"--data={merged_fdata}",
        "--reorder-blocks=ext-tsp",
        "--reorder-functions=cdsort",
        "--split-functions",
        "--split-all-cold",
        "--use-gnu-stack",
        "--dyno-stats",
    ], cwd=bolt_dir, env=os.environ, log_path=bolt_dir / "bolt-optimize.log")
    bin_bolt = place_binary(bolt_opt_raw, "clang-thinlto-pgo-bolt", do_strip=True)

    receipt = {
        "compiler": bench.command_text([tools["clang"], "--version"]).splitlines()[0],
        "lld": bench.command_text([tools["lld"], "--version"]).splitlines()[0],
        "bolt": bench.command_text([tools["llvm_bolt"], "--version"]).splitlines()[:2],
        "arch_flags": args.arch_flags,
        "opt_level": args.opt_level,
        "zlib_dir": str(args.zlib_dir) if args.zlib_dir else None,
        "format_sha256": bench.digest(args.fmt),
        "baseline_sha256": bench.digest(args.baseline),
        "training_inputs": trained_pgo,
        "bolt_training_inputs": trained_bolt,
        "profraw_count": len(profraws),
        "merged_profdata_bytes": merged_prof.stat().st_size,
        "merged_profdata_sha256": bench.digest(merged_prof),
        "fdata_count": len(fdatas),
        "merged_fdata_bytes": merged_fdata.stat().st_size,
        "merged_fdata_sha256": bench.digest(merged_fdata),
        "bolt_hot_symbols": hot_hits,
        "binaries": {
            "clang-thinlto": {"path": str(bin_thinlto), "sha256": bench.digest(bin_thinlto),
                              "bytes": bin_thinlto.stat().st_size},
            "clang-thinlto-pgo": {"path": str(bin_pgo), "sha256": bench.digest(bin_pgo),
                                  "bytes": bin_pgo.stat().st_size},
            "clang-thinlto-pgo-bolt": {"path": str(bin_bolt), "sha256": bench.digest(bin_bolt),
                                       "bytes": bin_bolt.stat().st_size},
        },
    }
    write_json_atomic(work / "build.json", receipt)
    print("Build receipt written to", work / "build.json", flush=True)


def run_workflow(case, engine, fmt, expected_oracle, timeout):
    stem = Path(case["main"]).stem
    tex = execution.xelatex_cmd(engine, case["main"], fmt)
    with tempfile.TemporaryDirectory(prefix="bt-llvm-cmp-") as tmp:
        job = Path(tmp)
        bench.prepare(case, job)
        total_s = 0.0
        cpu_s = 0.0
        peak_kib = 0
        for n in range(1, case["passes"] + 1):
            step = execution.execute(tex, job, timeout)
            total_s += step.seconds
            cpu_s += step.user + step.system
            peak_kib = max(peak_kib, step.peak_kib)
            for task in workflow.tools(case):
                if task["after"] == n:
                    tool = task["name"]
                    tstep = execution.execute(
                        [tool, *workflow.tool_args(tool, task.get("stem", stem))],
                        job, task.get("timeout") or timeout)
                    total_s += tstep.seconds
                    cpu_s += tstep.user + tstep.system
                    peak_kib = max(peak_kib, tstep.peak_kib)
        observed = oracle.fingerprint(job / (stem + ".pdf"), case)
        if strip_oracle(observed) != strip_oracle(expected_oracle):
            diffs = bench.differences(strip_oracle(expected_oracle), strip_oracle(observed))
            raise ValueError(f"{case['id']} ({engine}) oracle mismatch: {'; '.join(diffs)}")
    return dict(total_s=total_s, cpu_s=cpu_s, peak_kib=peak_kib)


def compare_variants(args, catalog, base):
    require_new_output(args.output)
    if args.pairs < 2 or args.pairs % 2:
        raise ValueError("--pairs must be a positive even integer")

    engines = {}
    for spec in args.engine:
        label, sep, path_s = spec.partition("=")
        if not sep or not label or not path_s:
            raise ValueError(f"expected LABEL=PATH, got {spec}")
        engines[label] = bench.executable(path_s)
    if len(engines) < 2:
        raise ValueError("need at least two --engine LABEL=PATH entries")
    baseline_key = args.baseline_label or next(iter(engines))
    if baseline_key not in engines:
        raise ValueError(f"--baseline-label {baseline_key} not in --engine labels")

    selected = tuple(args.cases) if args.cases else ABLATION_CASES
    if args.exclude_train:
        overlap = set(selected).intersection(TRAIN)
        if overlap:
            raise ValueError(f"selected cases overlap TRAIN: {sorted(overlap)}")

    env = bench.environment(engines[baseline_key], args.fmt, {c: catalog[c] for c in selected})
    validate_baseline(base, env)

    labels = list(engines)
    report = {
        "environment": {
            "format_sha256": bench.digest(args.fmt),
            "baseline_sha256": bench.digest(args.baseline),
            "cpu_affinity": sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
            "engines": {k: {"path": str(v), "sha256": bench.digest(v),
                            "bytes": Path(v).stat().st_size}
                        for k, v in engines.items()},
        },
        "baseline_label": baseline_key,
        "pairs": args.pairs,
        "warmups": args.warmups,
        "cases": {},
    }

    for cid in selected:
        case = catalog[cid]
        ref_oracle = base["cases"][cid]["oracle"]
        print(f"=== {cid} (passes={case['passes']}) ===", flush=True)

        def one(label, _):
            res = run_workflow(case, engines[label], args.fmt, ref_oracle, args.timeout)
            print(f"  {cid} {label}: {res['total_s']:.3f}s", flush=True)
            return res

        samples = paired_trials(labels, one, warmups=args.warmups, pairs=args.pairs,
                                alternating=(len(labels) == 2))
        summary = {}
        for label in labels:
            row = metrics(samples[label])
            if label != baseline_key:
                row[f"vs_{baseline_key}"] = comparison(samples, label, baseline_key=baseline_key)
            summary[label] = row
        report["cases"][cid] = {"passes": case["passes"], "samples": samples, "summary": summary}

    write_json_atomic(args.output, report)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)

    pb = sub.add_parser("build")
    pb.add_argument("--work", type=Path, required=True)
    pb.add_argument("--fmt", type=Path, required=True)
    pb.add_argument("--baseline", type=Path, required=True)
    pb.add_argument("--arch-flags", default="")
    pb.add_argument("--opt-level", choices=("2", "3"), default="2")
    pb.add_argument("--jobs", type=int, default=8)
    pb.add_argument("--zlib-dir", type=Path)
    pb.add_argument("--clang", default="clang-18")
    pb.add_argument("--clangxx", default="clang++-18")
    pb.add_argument("--lld", default="ld.lld-18")
    pb.add_argument("--llvm-ar", default="llvm-ar-18")
    pb.add_argument("--llvm-ranlib", default="llvm-ranlib-18")
    pb.add_argument("--llvm-nm", default="llvm-nm-18")
    pb.add_argument("--llvm-profdata", default="llvm-profdata-18")
    pb.add_argument("--llvm-bolt", default="llvm-bolt-18")
    pb.add_argument("--merge-fdata", default="merge-fdata-18")
    pb.add_argument("--llvm-strip", default="llvm-strip-18")

    pc = sub.add_parser("compare")
    pc.add_argument("--engine", action="append", required=True, metavar="LABEL=PATH")
    pc.add_argument("--baseline-label")
    pc.add_argument("--fmt", type=Path, required=True)
    pc.add_argument("--baseline", type=Path, required=True)
    pc.add_argument("--case", action="append", dest="cases")
    pc.add_argument("--exclude-train", action="store_true")
    pc.add_argument("--pairs", type=int, default=6)
    pc.add_argument("--warmups", type=int, default=1)
    pc.add_argument("--timeout", type=int, default=240)
    pc.add_argument("--output", type=Path, required=True)

    args = ap.parse_args()
    reset_bangtex_env(fixed=True)
    args.fmt = args.fmt.resolve(strict=True)
    args.baseline = args.baseline.resolve(strict=True)
    if args.command == "build":
        args.work = args.work.resolve()
        if args.zlib_dir is not None:
            args.zlib_dir = args.zlib_dir.resolve(strict=True)
    base = load_json(args.baseline)
    if base["errors"] or base["mode"] != "pdf" or bench.digest(args.fmt) != base["environment"]["format_sha256"]:
        ap.error("need a valid PDF reference matching --fmt")

    if args.command == "build":
        build_all(args, bench.catalog(), base["cases"])
    else:
        compare_variants(args, bench.catalog("full"), base)


if __name__ == "__main__":
    main()
