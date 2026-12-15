"""Isolated build, 23-case fault verification, and paired benchmarks for zlib-ng."""

import argparse
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tarfile
import tempfile

from common import (REPO_ROOT, bench, comparison, execution, load_json,
                    materialize, metrics, oracle, paired_trials,
                    require_new_output, reset_bangtex_env, strip_oracle,
                    validate_baseline, workflow, write_json_atomic)


GZIP_CASES = (
    "startup-page",
    "ams-guide",
    "indexed-handbook",
    "thu-dissertation",
    "polyglot-math",
    "ieee-paper",
    "image-atlas",
    "xdv-images",
)
PLAIN_CASES = ("startup-page", "thu-dissertation", "image-atlas")


def run_cmd(argv, *, cwd=None, env=None, log_path=None):
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("wb") as handle:
            subprocess.run(argv, cwd=cwd, env=env, stdout=handle,
                           stderr=subprocess.STDOUT, check=True)
    else:
        subprocess.run(argv, cwd=cwd, env=env, check=True)


def build_zlib_ng(tarball, work, *, arch_flags="", jobs=4):
    src_root = work / "zlib-ng-src"
    build_dir = work / "zlib-ng-build"
    install_dir = work / "zlib-ng-install"
    src_root.mkdir(parents=True)
    build_dir.mkdir(parents=True)
    with tarfile.open(tarball, "r:gz") as tf:
        tf.extractall(src_root)
    subdirs = [p for p in src_root.iterdir() if p.is_dir()]
    if len(subdirs) != 1:
        raise ValueError(f"expected single directory inside {tarball}, got {subdirs}")
    src_dir = subdirs[0]

    env = dict(os.environ)
    cflags = f"-O3 -g {arch_flags}".strip()
    env["CFLAGS"] = cflags
    run_cmd([str(src_dir / "configure"), "--zlib-compat", "--static",
             f"--prefix={install_dir}"],
            cwd=build_dir, env=env, log_path=work / "zlib-ng-configure.log")
    run_cmd(["make", f"-j{jobs}"], cwd=build_dir, env=env,
            log_path=work / "zlib-ng-make.log")
    run_cmd(["make", "install"], cwd=build_dir, env=env,
            log_path=work / "zlib-ng-install.log")
    if not (install_dir / "lib/libz.a").is_file():
        raise ValueError("zlib-ng did not produce libz.a")
    return install_dir


def build_bangtex_with_zlib_ng(install_dir, work, *, arch_flags="", jobs=4):
    obj = work / "bangtex-obj"
    obj.mkdir(parents=True)
    env = dict(os.environ)
    cflags = f"-O2 -g -fcommon {arch_flags} -Wdeclaration-after-statement -Wno-parentheses-equality".strip()
    cxxflags = f"-O2 -g -std=gnu++11 {arch_flags}".strip()
    env["CFLAGS"] = cflags
    env["CXXFLAGS"] = cxxflags
    env["ac_cv_header_stdc"] = "yes"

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
        "--with-system-zlib",
        f"--with-zlib-includes={install_dir / 'include'}",
        f"--with-zlib-libdir={install_dir / 'lib'}",
        "--without-system-icu",
        "--without-system-graphite2",
        "--without-system-harfbuzz",
    ]
    run_cmd(conf, cwd=obj, env=env, log_path=work / "bangtex-configure.log")
    run_cmd(["make", f"-j{jobs}"], cwd=obj, env=env, log_path=work / "bangtex-make-top.log")
    run_cmd(["make", f"-j{jobs}", "-C", "texk/kpathsea", "libkpathsea.la"],
            cwd=obj, env=env, log_path=work / "bangtex-make-kpse.log")
    run_cmd(["make", f"-j{jobs}", "-C", "texk/web2c/web2c"],
            cwd=obj, env=env, log_path=work / "bangtex-make-web2c.log")
    run_cmd(["make", f"-j{jobs}", "-C", "texk/web2c", "xetex"],
            cwd=obj, env=env, log_path=work / "bangtex-make-xetex.log")

    sync_bin = work / "bangtex-sync"
    shutil.copy2(obj / "texk/web2c/xetex", sync_bin)
    subprocess.run(["strip", str(sync_bin)], check=True)

    # Also build an isolated prefetch-enabled binary linked against the same zlib-ng libz.a.
    pf_dir = work / "prefetch-link"
    pf_dir.mkdir(parents=True)
    web2c = obj / "texk/web2c"
    xe_src = REPO_ROOT / "source/texk/web2c/xetexdir"
    mk_frag = pf_dir / "zlibng_prefetch.mk"
    mk_frag.write_text(
        f"include {REPO_ROOT / 'benchmarks/profiling/web2c-common.mk'}\n"
        ".PHONY: zlibng-prefetch\n"
        "zlibng-prefetch:\n"
        f"\t$(bt_libxetex_cc) -DBANGTEX_HAVE_PREFETCH -pthread -c {xe_src}/bangtex-format.c -o {pf_dir}/bangtex-format.o\n"
        f"\t$(bt_libxetex_cc) -DBANGTEX_HAVE_PREFETCH -pthread -c {xe_src}/format-prefetch.c -o {pf_dir}/format-prefetch.o\n"
        f"\t$(bt_link) -pthread -o {pf_dir}/bangtex $(xetex_OBJECTS) "
        f"{pf_dir}/bangtex-format.o {pf_dir}/format-prefetch.o $(xetex_LDADD) $(LIBS)\n",
        encoding="ascii",
    )
    run_cmd(["make", "-s", "-o", "Makefile", "-f", "Makefile", "-f", str(mk_frag),
             "zlibng-prefetch"],
            cwd=web2c, env=env, log_path=work / "bangtex-make-prefetch.log")
    pf_bin = work / "bangtex-prefetch"
    shutil.copy2(pf_dir / "bangtex", pf_bin)
    subprocess.run(["strip", str(pf_bin)], check=True)

    driver = bench.executable("xdvipdfmx")
    (work / "xdvipdfmx").symlink_to(driver)
    return sync_bin, pf_bin, obj


def verify_stream_and_faults(install_dir, before_engine, sync_bin, pf_bin, fmt, work):
    xe = REPO_ROOT / "source/texk/web2c/xetexdir"
    inc = install_dir / "include"
    libz = install_dir / "lib/libz.a"

    # 1. Standalone format-stream-test with ASan/UBSan/LSan against zlib-ng.
    stream_exe = work / "test-stream-zlibng"
    run_cmd([
        "cc", "-O1", "-g", "-no-pie", "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer", f"-I{xe}", f"-I{inc}",
        str(xe / "bangtex-format.c"), str(REPO_ROOT / "benchmarks/format-stream-test.c"),
        "-Wl,--wrap=dup", "-Wl,--wrap=fclose", "-Wl,--wrap=malloc",
        "-Wl,--wrap=gzdopen", "-Wl,--wrap=gzbuffer", "-Wl,--wrap=gzsetparams",
        "-Wl,--wrap=gzclose", "-Wl,--wrap=gzread", "-Wl,--wrap=gzwrite",
        str(libz), "-o", str(stream_exe),
    ], log_path=work / "stream-test-build.log")
    san_env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=1",
               "UBSAN_OPTIONS": "halt_on_error=1"}
    run_cmd([str(stream_exe)], cwd=work, env=san_env,
            log_path=work / "stream-test-run.log")

    # 2. Standalone prefetch-test with ASan/UBSan and TSan against zlib-ng.
    pf_test = work / "test-prefetch-zlibng"
    pf_wraps = [
        "-Wl,--wrap=pthread_create", "-Wl,--wrap=calloc",
        "-Wl,--wrap=read", "-Wl,--wrap=pthread_cond_wait",
    ]
    run_cmd([
        "cc", "-O1", "-g", "-no-pie", "-pthread", "-DBANGTEX_HAVE_PREFETCH",
        "-fsanitize=address,undefined", "-fno-omit-frame-pointer",
        f"-I{xe}", f"-I{inc}",
        str(xe / "bangtex-format.c"), str(xe / "format-prefetch.c"),
        str(REPO_ROOT / "benchmarks/profiling/prefetch-test.c"),
        *pf_wraps, str(libz), "-o", str(pf_test),
    ], log_path=work / "prefetch-test-build.log")
    run_cmd([str(pf_test)], cwd=work, env=san_env,
            log_path=work / "prefetch-test-run.log")

    pf_tsan = work / "test-prefetch-zlibng-tsan"
    run_cmd([
        "cc", "-O1", "-g", "-fPIE", "-pie", "-pthread", "-DBANGTEX_HAVE_PREFETCH",
        "-fsanitize=thread", "-fno-omit-frame-pointer",
        f"-I{xe}", f"-I{inc}",
        str(xe / "bangtex-format.c"), str(xe / "format-prefetch.c"),
        str(REPO_ROOT / "benchmarks/profiling/prefetch-test.c"),
        *pf_wraps, str(libz), "-o", str(pf_tsan),
    ], log_path=work / "prefetch-tsan-build.log")
    for attempt in range(5):
        res = subprocess.run([str(pf_tsan)], cwd=work, capture_output=True, text=True)
        (work / "prefetch-tsan-run.log").write_text(res.stdout + res.stderr)
        if res.returncode == 0:
            break
        if "unexpected memory mapping" not in (res.stdout + res.stderr) or attempt == 4:
            raise subprocess.CalledProcessError(res.returncode, [str(pf_tsan)],
                                                res.stdout, res.stderr)

    # 3. 23-case differential fault check: sync zlib-ng vs prefetch zlib-ng AND vs before engine.
    faults_self = work / "faults-zlibng-self.json"
    run_cmd([
        "python3", "-B", str(REPO_ROOT / "benchmarks/profiling/phase3_faults.py"),
        "--before", str(sync_bin), "--engine", str(pf_bin),
        "--format", str(fmt), "--output", str(faults_self),
    ], cwd=REPO_ROOT, log_path=work / "faults-self.log")

    faults_vs_orig = work / "faults-vs-orig.json"
    orig_match = True
    try:
        run_cmd([
            "python3", "-B", str(REPO_ROOT / "benchmarks/profiling/phase3_faults.py"),
            "--before", str(before_engine), "--engine", str(pf_bin),
            "--format", str(fmt), "--output", str(faults_vs_orig),
        ], cwd=REPO_ROOT, log_path=work / "faults-vs-orig.log")
    except subprocess.CalledProcessError:
        orig_match = False

    # 4. Bidirectional -ini format interoperability (zlib 1.2.8 <-> zlib-ng).
    interop = {}
    with tempfile.TemporaryDirectory(prefix="bt-zlib-interop-") as tmp:
        td = Path(tmp)
        (td / "seed.tex").write_text(
            "\\catcode`\\{=1\\catcode`\\}=2\\catcode`\\#=6\\def\\greet#1{HELLO-#1}\\dump\n",
            encoding="ascii")
        (td / "use.tex").write_text(
            "\\immediate\\write16{INTEROP:\\greet{OK}}\\end\n", encoding="ascii")
        env = execution.clean_env({"TEXFORMATS": str(td)}, fixed=True)
        for tag, writer, reader in (
            ("zlibng_to_orig", sync_bin, before_engine),
            ("orig_to_zlibng", before_engine, sync_bin),
            ("orig_to_zlibng_prefetch", before_engine, pf_bin),
        ):
            fmt_name = f"fmt_{tag}"
            (td / f"{fmt_name}.fmt").unlink(missing_ok=True)
            subprocess.run([str(writer), "-ini", "-no-pdf", "-interaction=nonstopmode",
                            f"-jobname={fmt_name}", "seed.tex"],
                           cwd=td, env=env, check=True, capture_output=True, timeout=60)
            r_env = dict(env)
            if tag.endswith("_prefetch"):
                r_env["BANGTEX_FMT_PREFETCH"] = "1"
            res = subprocess.run([str(reader), "-no-pdf", "-interaction=nonstopmode",
                                  f"-fmt={fmt_name}", "use.tex"],
                                 cwd=td, env=r_env, check=True, capture_output=True,
                                 text=True, timeout=60)
            if "INTEROP:HELLO-OK" not in res.stdout:
                raise ValueError(f"interop failed for {tag}: {res.stdout}")
            interop[tag] = dict(fmt_bytes=(td / f"{fmt_name}.fmt").stat().st_size, ok=True)

    return dict(
        stream_asan_ok=True,
        prefetch_asan_ok=True,
        faults_self_23_ok=True,
        faults_vs_orig_23_ok=orig_match,
        interop=interop,
    )


def run_workflow(case, engine, fmt, expected_oracle, timeout, *, env_extra=None):
    stem = Path(case["main"]).stem
    tex = execution.xelatex_cmd(engine, case["main"], fmt)
    old_env = {k: os.environ.get(k) for k in (env_extra or {})}
    try:
        for k, v in (env_extra or {}).items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        with tempfile.TemporaryDirectory(prefix="bt-zng-bench-") as tmp:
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
                raise ValueError(f"{case['id']} oracle mismatch: {'; '.join(diffs)}")
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return dict(total_s=total_s, cpu_s=cpu_s, peak_kib=peak_kib)


def benchmark_ini_dump(before_engine, sync_bin, timeout):
    def one(label, _):
        eng = before_engine if label == "before" else sync_bin
        with tempfile.TemporaryDirectory(prefix="bt-zng-ini-") as tmp:
            job = Path(tmp)
            step = execution.execute(
                [str(eng), "-ini", "-etex", "-interaction=nonstopmode",
                 "-jobname=xelatex", "xelatex.ini"],
                job, timeout)
            fmt_bytes = (job / "xelatex.fmt").stat().st_size
        return dict(total_s=step.seconds, cpu_s=step.user + step.system,
                    peak_kib=step.peak_kib, fmt_bytes=fmt_bytes)

    samples = paired_trials(("before", "zlib_ng"), one, warmups=1, pairs=4)
    return dict(
        samples=samples,
        before=metrics(samples["before"]),
        zlib_ng=metrics(samples["zlib_ng"]),
        vs_before=comparison(samples, "zlib_ng", baseline_key="before"),
        fmt_bytes=dict(before=samples["before"][0]["fmt_bytes"],
                       zlib_ng=samples["zlib_ng"][0]["fmt_bytes"]),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tarball", type=Path, required=True)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True)
    p.add_argument("--arch-flags", default="")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--pairs", type=int, default=6)
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p)
    if args.work.exists():
        p.error("--work must be a new directory")

    reset_bangtex_env(fixed=True)
    before = Path(bench.executable(args.before))
    fmt = args.format.resolve(strict=True)
    base = load_json(args.baseline)
    catalog = bench.catalog("full")
    env = bench.environment(str(before), fmt, {cid: catalog[cid] for cid in GZIP_CASES})
    validate_baseline(base, env)

    args.work.mkdir(parents=True)
    print("Building zlib-ng...", flush=True)
    install_dir = build_zlib_ng(args.tarball.resolve(strict=True), args.work,
                                arch_flags=args.arch_flags, jobs=args.jobs)
    print("Building BangTex linked against zlib-ng...", flush=True)
    sync_bin, pf_bin, _ = build_bangtex_with_zlib_ng(install_dir, args.work,
                                                     arch_flags=args.arch_flags,
                                                     jobs=args.jobs)
    version_out = bench.command_text([str(sync_bin), "--version"])
    print("zlib-ng engine version line:",
          [l for l in version_out.splitlines() if "zlib" in l.lower()], flush=True)

    print("Running stream/prefetch sanitizers, 23-case fault check & format interop...", flush=True)
    safety = verify_stream_and_faults(install_dir, before, sync_bin, pf_bin, fmt, args.work)
    print("Safety results:", safety, flush=True)

    report = {
        "tarball": str(args.tarball),
        "tarball_sha256": bench.digest(args.tarball),
        "arch_flags": args.arch_flags,
        "before_sha256": bench.digest(before),
        "sync_sha256": bench.digest(sync_bin),
        "prefetch_sha256": bench.digest(pf_bin),
        "version_output": version_out,
        "safety": safety,
        "gzip_sync": {},
        "gzip_prefetch": {},
        "plain_sync": {},
    }

    # 1. Default gzip sync
    for cid in GZIP_CASES:
        case = catalog[cid]
        ref_oracle = base["cases"][cid]["oracle"]
        print(f"=== gzip_sync {cid} ===", flush=True)

        def one(label, _):
            eng = before if label == "before" else sync_bin
            res = run_workflow(case, str(eng), fmt, ref_oracle, args.timeout)
            print(f"  {cid} {label}: {res['total_s']:.3f}s", flush=True)
            return res

        samples = paired_trials(("before", "zlib_ng"), one, warmups=1, pairs=args.pairs)
        report["gzip_sync"][cid] = dict(
            samples=samples,
            before=metrics(samples["before"]),
            zlib_ng=metrics(samples["zlib_ng"]),
            vs_before=comparison(samples, "zlib_ng", baseline_key="before"),
        )

    # 2. Gzip with BANGTEX_FMT_PREFETCH=1
    for cid in ("startup-page", "ams-guide", "indexed-handbook", "thu-dissertation", "ieee-paper"):
        case = catalog[cid]
        ref_oracle = base["cases"][cid]["oracle"]
        print(f"=== gzip_prefetch {cid} ===", flush=True)

        def one(label, _):
            eng = before if label == "before" else pf_bin
            res = run_workflow(case, str(eng), fmt, ref_oracle, args.timeout,
                               env_extra={"BANGTEX_FMT_PREFETCH": "1"})
            print(f"  {cid} {label}: {res['total_s']:.3f}s", flush=True)
            return res

        samples = paired_trials(("before", "zlib_ng"), one, warmups=1, pairs=args.pairs)
        report["gzip_prefetch"][cid] = dict(
            samples=samples,
            before=metrics(samples["before"]),
            zlib_ng=metrics(samples["zlib_ng"]),
            vs_before=comparison(samples, "zlib_ng", baseline_key="before"),
        )

    # 3. Plain format check (verify zero regression, test PNG/PDF reading in image-atlas)
    plain_fmt = materialize(fmt, args.work / "plain-cache")
    for cid in PLAIN_CASES:
        case = catalog[cid]
        ref_oracle = base["cases"][cid]["oracle"]
        print(f"=== plain_sync {cid} ===", flush=True)

        def one(label, _):
            eng = before if label == "before" else sync_bin
            res = run_workflow(case, str(eng), plain_fmt, ref_oracle, args.timeout)
            print(f"  {cid} {label}: {res['total_s']:.3f}s", flush=True)
            return res

        samples = paired_trials(("before", "zlib_ng"), one, warmups=1, pairs=args.pairs)
        report["plain_sync"][cid] = dict(
            samples=samples,
            before=metrics(samples["before"]),
            zlib_ng=metrics(samples["zlib_ng"]),
            vs_before=comparison(samples, "zlib_ng", baseline_key="before"),
        )

    # 4. -ini xelatex.fmt build time
    print("=== -ini xelatex.fmt ===", flush=True)
    report["ini_dump"] = benchmark_ini_dump(before, sync_bin, args.timeout)

    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
