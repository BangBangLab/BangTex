#!/usr/bin/env python3
"""Phase 11 paired benchmark: native C preamble validator and expanded audited preamble caching.

Run pinned to two idle cores, e.g.:
  taskset -c 6,7 python3 benchmarks/profiling/phase11_preamble.py \
      --engine build/bangtex-pgo/bangtex \
      --format build/formats/xelatex.fmt \
      --out benchmarks/profiling/phase11-preamble.json
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "benchmarks"))
sys.path.insert(0, str(REPO / "tools"))

import bench
import bangtex_preamble as pre
import bangtex_zygote as bz

MULTIPASS = REPO / "tools" / "bangtex-multipass"
TEXMFCNF_DEFAULT = "/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def base_env():
    env = dict(os.environ)
    env.setdefault("TEXMFCNF", TEXMFCNF_DEFAULT)
    env.update(bench.FIXED_ENV)
    return env


def stage_case(name, cat, dest, xjtu_repo):
    if name == "XJTU-thesis-2025":
        dest.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tf:
            zpath = Path(tf.name)
        try:
            subprocess.run(
                ["git", "-C", str(xjtu_repo), "archive", "--format=zip", "-o", str(zpath), "HEAD"],
                check=True, capture_output=True,
            )
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(dest)
        finally:
            zpath.unlink(missing_ok=True)
        return "main.tex", "", 3, [{"after": 1, "name": "biber"}]
    c = cat[name]
    bench.prepare(c, dest)
    return c["main"], c.get("preamble", ""), c["passes"], c.get("tools", [])


def split_audited_preamble(work, main_tex, extra_pre):
    src = (work / main_tex).read_text(encoding="utf-8")
    idx = src.find(r"\begin{document}")
    if idx < 0:
        raise ValueError(f"missing \\begin{{document}} in {work / main_tex}")
    preamble = (extra_pre + "\n" if extra_pre else "") + src[:idx]
    body = src[idx:]
    (work / "bt_pre.tex").write_text(pre.GUARD + "\n" + preamble, encoding="utf-8")
    (work / main_tex).write_text("\\input{bt_pre.tex}\n" + body, encoding="utf-8")
    cfg = work / "bt_pre.json"
    cfg.write_text(json.dumps({"static": True, "preamble": "bt_pre.tex", "audit": True}))
    return work / main_tex, cfg


def run_multipass_engine(work, engine, fmt_path, main_tex, extra_pre, passes, tools, env, *, zygote_sock=None):
    stem = Path(main_tex).stem
    for pnum in range(1, passes + 1):
        no_pdf = pnum < passes
        arg = (extra_pre + f"\\input{{{main_tex}}}") if extra_pre else main_tex
        argv = [
            str(engine), "-progname=xelatex", "-interaction=nonstopmode",
            "-file-line-error", "-halt-on-error", "-no-shell-escape",
            f"-fmt={fmt_path}", f"-jobname={stem}",
        ]
        if no_pdf:
            argv.append("-no-pdf")
        argv.append(arg)
        if zygote_sock:
            devnull_r = os.open(os.devnull, os.O_RDONLY)
            devnull_w = os.open(os.devnull, os.O_WRONLY)
            try:
                kind, code = bz.run_over_socket(
                    zygote_sock, argv, cwd=work, env=env,
                    stdin_fd=devnull_r, stdout_fd=devnull_w, stderr_fd=devnull_w,
                )
            finally:
                os.close(devnull_r)
                os.close(devnull_w)
            if kind != bz.RESP_EXITED or code != 0:
                raise RuntimeError(f"zygote pass {pnum} failed: kind={kind} code={code}")
        else:
            res = subprocess.run(argv, cwd=work, env=env, capture_output=True)
            if res.returncode != 0:
                raise RuntimeError(f"cold pass {pnum} failed rc={res.returncode}: {res.stdout[-400:]}")
        for t in tools:
            if t["after"] == pnum:
                subprocess.run(
                    [t["name"], t.get("stem", stem)],
                    cwd=work, env=env, check=True, capture_output=True,
                )
    return work / f"{stem}.pdf"


def bench_validator(engine, fmt, cases, cat, xjtu_repo, env, warmup, pairs):
    """Benchmark native C verify-cache vs Python fallback materialize() hit latency."""
    results = {}
    for name in cases:
        with tempfile.TemporaryDirectory(prefix=f"p11-val-{name}-") as td:
            td = Path(td)
            work = td / "work"
            cache = td / "cache"
            main_tex, extra_pre, _passes, _tools = stage_case(name, cat, work, xjtu_repo)
            doc, cfg = split_audited_preamble(work, main_tex, extra_pre)

            saved = os.environ.copy()
            os.environ.clear()
            os.environ.update(env)
            try:
                pre_fmt, hit = pre.materialize(engine, fmt, doc, cfg, cache)
                assert not hit
                fmt_size_mb = round(pre_fmt.stat().st_size / (1024 * 1024), 2)
                rec = json.loads((pre_fmt.parent / "current.json").read_bytes())["record"]
                n_inputs = len(rec["inputs"])

                native_ms, py_ms = [], []
                for it in range(warmup + pairs):
                    order = ("native", "python") if (it % 2 == 0) else ("python", "native")
                    pair_vals = {}
                    for mode in order:
                        if mode == "python":
                            os.environ["BANGTEX_PREAMBLE_CHECK"] = "0"
                        else:
                            os.environ.pop("BANGTEX_PREAMBLE_CHECK", None)
                        t0 = time.perf_counter()
                        f_hit, is_hit = pre.materialize(engine, fmt, doc, cfg, cache)
                        t1 = time.perf_counter()
                        assert is_hit and f_hit == pre_fmt
                        pair_vals[mode] = (t1 - t0) * 1000.0
                    if it >= warmup:
                        native_ms.append(pair_vals["native"])
                        py_ms.append(pair_vals["python"])
            finally:
                os.environ.clear()
                os.environ.update(saved)

            n_med = statistics.median(native_ms)
            p_med = statistics.median(py_ms)
            results[name] = {
                "fmt_mib": fmt_size_mb,
                "inputs_count": n_inputs,
                "native_ms": [round(x, 2) for x in native_ms],
                "python_ms": [round(x, 2) for x in py_ms],
                "native_median_ms": round(n_med, 2),
                "python_median_ms": round(p_med, 2),
                "speedup": round(p_med / n_med, 2),
                "saved_ms": round(p_med - n_med, 2),
            }
            print(f"[validator] {name:24s} ({fmt_size_mb:5.1f} MiB, {n_inputs:3d} inputs): "
                  f"Py={p_med:6.1f} ms -> C={n_med:5.1f} ms ({p_med/n_med:.2f}x, -{p_med-n_med:.1f} ms)",
                  flush=True)
    return results


def bench_end_to_end(engine, fmt, cases, cat, xjtu_repo, env, warmup, pairs):
    """Benchmark full multi-pass AND single-pass body edit across Cold, Preamble CLI, and Preamble+Zygote."""
    results = {}
    for name in cases:
        with tempfile.TemporaryDirectory(prefix=f"p11-e2e-{name}-") as td:
            td = Path(td)
            src_cold = td / "src_cold"
            src_warm = td / "src_warm"
            cache = td / "cache"
            zdir = td / "zygote"

            main_tex, extra_pre, passes, tools = stage_case(name, cat, src_cold, xjtu_repo)
            stage_case(name, cat, src_warm, xjtu_repo)
            doc_warm, cfg_warm = split_audited_preamble(src_warm, main_tex, extra_pre)

            # Build audited preamble once and time it
            saved = os.environ.copy()
            os.environ.clear()
            os.environ.update(env)
            try:
                t0 = time.perf_counter()
                pre_fmt, hit = pre.materialize(engine, fmt, doc_warm, cfg_warm, cache)
                build_fmt_s = time.perf_counter() - t0
                assert not hit
            finally:
                os.environ.clear()
                os.environ.update(saved)

            # Prepare converged workspaces for single-pass body edit timing
            conv_cold = td / "conv_cold"
            conv_cli = td / "conv_cli"
            conv_zyg = td / "conv_zyg"
            shutil.copytree(src_cold, conv_cold)
            shutil.copytree(src_warm, conv_cli)
            shutil.copytree(src_warm, conv_zyg)
            cold_ref_pdf = run_multipass_engine(conv_cold, engine, fmt, main_tex, extra_pre, passes, tools, env)
            cli_ref_pdf = run_multipass_engine(conv_cli, engine, pre_fmt, main_tex, "", passes, tools, env)
            cold_sha = sha256_file(cold_ref_pdf)
            cli_sha = sha256_file(cli_ref_pdf)
            assert cold_sha == cli_sha, f"PDF mismatch on {name}: cold={cold_sha} cli={cli_sha}"

            # Start Zygote supervisor + warm worker for this audited preamble
            info = bz.ensure_zygote(
                zdir, engine=str(engine), fmt=fmt, progname="xelatex",
                preamble_cache=cache, preamble_config=cfg_warm, doc=doc_warm,
                env=env, idle_timeout=600,
            )
            try:
                zyg_ref_pdf = run_multipass_engine(
                    conv_zyg, engine, Path(info["fmt"]), main_tex, "", passes, tools, env,
                    zygote_sock=info["socket"],
                )
                zyg_sha = sha256_file(zyg_ref_pdf)
                assert zyg_sha == cold_sha, f"Zygote PDF mismatch on {name}: cold={cold_sha} zyg={zyg_sha}"

                # 1. Full multi-pass paired timings (fresh workspace each run)
                full_cold, full_cli, full_zyg = [], [], []
                for it in range(warmup + pairs):
                    # Rotate order across iterations
                    modes = ["cold", "cli", "zyg"]
                    modes = modes[it % 3:] + modes[:it % 3]
                    run_t = {}
                    for m in modes:
                        w = td / f"run_{it}_{m}"
                        if m == "cold":
                            shutil.copytree(src_cold, w)
                            t0 = time.perf_counter()
                            pdf = run_multipass_engine(w, engine, fmt, main_tex, extra_pre, passes, tools, env)
                            run_t[m] = time.perf_counter() - t0
                        elif m == "cli":
                            shutil.copytree(src_warm, w)
                            # Include real cold-CLI native verify-cache preparation on the shared workspace!
                            t0 = time.perf_counter()
                            saved2 = os.environ.copy()
                            os.environ.clear()
                            os.environ.update(env)
                            try:
                                f_hit, is_hit = pre.materialize(engine, fmt, doc_warm, cfg_warm, cache)
                                assert is_hit
                            finally:
                                os.environ.clear()
                                os.environ.update(saved2)
                            pdf = run_multipass_engine(w, engine, f_hit, main_tex, "", passes, tools, env)
                            run_t[m] = time.perf_counter() - t0
                        else:
                            shutil.copytree(src_warm, w)
                            t0 = time.perf_counter()
                            zinfo = bz.ensure_zygote(
                                zdir, engine=str(engine), fmt=fmt, progname="xelatex",
                                preamble_cache=cache, preamble_config=cfg_warm, doc=doc_warm,
                                env=env, idle_timeout=600,
                            )
                            assert zinfo["hit"] and zinfo["preamble_hit"]
                            pdf = run_multipass_engine(
                                w, engine, Path(zinfo["fmt"]), main_tex, "", passes, tools, env,
                                zygote_sock=zinfo["socket"],
                            )
                            run_t[m] = time.perf_counter() - t0
                        assert sha256_file(pdf) == cold_sha
                        shutil.rmtree(w)
                    if it >= warmup:
                        full_cold.append(run_t["cold"])
                        full_cli.append(run_t["cli"])
                        full_zyg.append(run_t["zyg"])

                # 2. Single-pass converged body edit timings (1 pass -> PDF, realistic inner edit loop!)
                body_cold, body_cli, body_zyg = [], [], []
                for it in range(warmup + pairs):
                    modes = ["cold", "cli", "zyg"]
                    modes = modes[it % 3:] + modes[:it % 3]
                    run_t = {}
                    for m in modes:
                        if m == "cold":
                            t0 = time.perf_counter()
                            pdf = run_multipass_engine(conv_cold, engine, fmt, main_tex, extra_pre, 1, [], env)
                            run_t[m] = time.perf_counter() - t0
                        elif m == "cli":
                            t0 = time.perf_counter()
                            saved2 = os.environ.copy()
                            os.environ.clear()
                            os.environ.update(env)
                            try:
                                f_hit, is_hit = pre.materialize(engine, fmt, doc_warm, cfg_warm, cache)
                                assert is_hit
                            finally:
                                os.environ.clear()
                                os.environ.update(saved2)
                            pdf = run_multipass_engine(conv_cli, engine, f_hit, main_tex, "", 1, [], env)
                            run_t[m] = time.perf_counter() - t0
                        else:
                            t0 = time.perf_counter()
                            zinfo = bz.ensure_zygote(
                                zdir, engine=str(engine), fmt=fmt, progname="xelatex",
                                preamble_cache=cache, preamble_config=cfg_warm, doc=doc_warm,
                                env=env, idle_timeout=600,
                            )
                            assert zinfo["hit"] and zinfo["preamble_hit"]
                            pdf = run_multipass_engine(
                                conv_zyg, engine, Path(zinfo["fmt"]), main_tex, "", 1, [], env,
                                zygote_sock=zinfo["socket"],
                            )
                            run_t[m] = time.perf_counter() - t0
                        assert sha256_file(pdf) == cold_sha
                    if it >= warmup:
                        body_cold.append(run_t["cold"])
                        body_cli.append(run_t["cli"])
                        body_zyg.append(run_t["zyg"])
            finally:
                bz.stop_supervisor(zdir)

            fc_m, fcli_m, fz_m = statistics.median(full_cold), statistics.median(full_cli), statistics.median(full_zyg)
            bc_m, bcli_m, bz_m = statistics.median(body_cold), statistics.median(body_cli), statistics.median(body_zyg)
            pages = int([l.split(":")[1].strip() for l in
                         subprocess.check_output(["pdfinfo", str(cold_ref_pdf)]).decode().splitlines()
                         if l.startswith("Pages:")][0])

            results[name] = {
                "pages": pages,
                "passes": passes,
                "pdf_sha256": cold_sha,
                "pdf_byte_exact_all_modes": True,
                "build_fmt_s": round(build_fmt_s, 3),
                "full_cold_s": [round(x, 4) for x in full_cold],
                "full_cli_s": [round(x, 4) for x in full_cli],
                "full_zygote_s": [round(x, 4) for x in full_zyg],
                "full_cold_median_s": round(fc_m, 4),
                "full_cli_median_s": round(fcli_m, 4),
                "full_zygote_median_s": round(fz_m, 4),
                "full_cli_speedup": round(fc_m / fcli_m, 3),
                "full_zygote_speedup": round(fc_m / fz_m, 3),
                "body_cold_s": [round(x, 4) for x in body_cold],
                "body_cli_s": [round(x, 4) for x in body_cli],
                "body_zygote_s": [round(x, 4) for x in body_zyg],
                "body_cold_median_s": round(bc_m, 4),
                "body_cli_median_s": round(bcli_m, 4),
                "body_zygote_median_s": round(bz_m, 4),
                "body_cli_speedup": round(bc_m / bcli_m, 3),
                "body_zygote_speedup": round(bc_m / bz_m, 3),
            }
            print(
                f"[e2e] {name:22s} ({pages:2d}p, {passes}p): "
                f"full {fc_m:5.2f}s -> cli {fcli_m:5.2f}s ({fc_m/fcli_m:.2f}x) -> zyg {fz_m:5.2f}s ({fc_m/fz_m:.2f}x) | "
                f"body1 {bc_m:4.2f}s -> cli {bcli_m:4.2f}s ({bc_m/bcli_m:.2f}x) -> zyg {bz_m:4.2f}s ({bc_m/bz_m:.2f}x)",
                flush=True,
            )
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", type=Path, required=True)
    ap.add_argument("--format", type=Path, required=True)
    ap.add_argument("--xjtu-repo", type=Path, default=Path("/home/wangab/XJTU-thesis-2025"))
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--pairs", type=int, default=6)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    engine = args.engine.resolve(strict=True)
    fmt = args.format.resolve(strict=True)
    env = base_env()
    cat = bench.catalog("full")

    all_cases = [
        "thu-dissertation",
        "exam-table",
        "beamer-conference",
        "chess-lecture",
        "bilingual-thesis",
        "section-bibliographies",
    ]
    if args.xjtu_repo.is_dir():
        all_cases.append("XJTU-thesis-2025")

    val_cases = ["thu-dissertation", "exam-table"]
    if "XJTU-thesis-2025" in all_cases:
        val_cases.append("XJTU-thesis-2025")

    print("=== Phase 11 Benchmark 1: Native C Validator vs Python Validator ===", flush=True)
    validator_res = bench_validator(engine, fmt, val_cases, cat, args.xjtu_repo, env, args.warmup, args.pairs)

    print("\n=== Phase 11 Benchmark 2: Audited Preamble Caching (Cold vs CLI vs Zygote) ===", flush=True)
    e2e_res = bench_end_to_end(engine, fmt, all_cases, cat, args.xjtu_repo, env, args.warmup, args.pairs)

    payload = {
        "engine": str(engine),
        "engine_sha256": sha256_file(engine),
        "format": str(fmt),
        "format_sha256": sha256_file(fmt),
        "validator": str(pre.find_validator(engine)),
        "validator_sha256": sha256_file(pre.find_validator(engine)) if pre.find_validator(engine) else None,
        "warmup": args.warmup,
        "pairs": args.pairs,
        "validator_benchmark": validator_res,
        "e2e_benchmark": e2e_res,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved Phase 11 benchmark JSON to {args.out}")


if __name__ == "__main__":
    main()
