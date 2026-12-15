"""Paired benchmarks for Phase 10: BangTex persistent fork() CoW Zygote daemon."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from common import (bench, comparison, execution, load_json, metrics, oracle,
                    paired_trials, require_new_output, reset_bangtex_env,
                    strip_oracle, validate_baseline, workflow,
                    write_json_atomic)

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
import bangtex_zygote as bz


BASE_CASES = (
    "startup-page",
    "ieee-paper",
    "polyglot-math",
    "ams-guide",
    "exam-table",
    "image-atlas",
    "indexed-handbook",
    "thu-dissertation",
)


def _start_zygote(engine, fmt, sock_path, env):
    r_fd, w_fd = os.pipe()
    os.set_inheritable(w_fd, True)
    proc = subprocess.Popen(
        [
            str(engine),
            "-progname=xelatex",
            f"-fmt={fmt}",
            f"-zygote-serve={sock_path}",
            f"-zygote-ready-fd={w_fd}",
        ],
        pass_fds=(w_fd,),
        env=env,
        cwd=str(Path(sock_path).parent),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    os.close(w_fd)
    ready = b""
    while b"\n" not in ready:
        chunk = os.read(r_fd, 64)
        if not chunk:
            break
        ready += chunk
    os.close(r_fd)
    if not ready.startswith(b"READY "):
        err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        proc.kill()
        raise RuntimeError(f"zygote failed to start: {err}")
    if proc.stderr:
        proc.stderr.close()
    return proc


def _read_smaps_rollup(pid):
    out = {}
    try:
        for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
            if ":" in line:
                key, rest = line.split(":", 1)
                parts = rest.strip().split()
                if parts and parts[0].isdigit():
                    out[key] = int(parts[0])
    except OSError:
        pass
    return out


def _run_base_case(case, engine, fmt, mode, sock_path, expected_oracle, timeout):
    stem = Path(case["main"]).stem
    env = {**os.environ, **execution.FIXED_ENV}
    with tempfile.TemporaryDirectory(prefix=f"bt-p10-{mode}-") as tmp:
        job = Path(tmp)
        bench.prepare(case, job)
        t0 = time.perf_counter()
        pass_s = []
        for n in range(1, case["passes"] + 1):
            # Final-pass PDF policy (matches bangtex-multipass default for multi-pass)
            # except single-pass cases always emit PDF.
            no_pdf = n < case["passes"]
            cmd = execution.xelatex_cmd(engine, case["main"], fmt, no_pdf=no_pdf)
            pt0 = time.perf_counter()
            if mode == "cold":
                step = execution.execute(cmd, job, timeout)
                pt = step.seconds
            elif mode == "zygote_c":
                zcmd = [cmd[0], f"-zygote-socket={sock_path}", "-zygote-require", *cmd[1:]]
                step = execution.execute(zcmd, job, timeout)
                pt = step.seconds
            elif mode == "zygote_py":
                with open(os.devnull, "r+b") as devnull:
                    kind, code = bz.run_over_socket(
                        sock_path, cmd, cwd=job, env=env,
                        stdin_fd=devnull.fileno(),
                        stdout_fd=devnull.fileno(),
                        stderr_fd=devnull.fileno(),
                    )
                pt = time.perf_counter() - pt0
                if kind != bz.RESP_EXITED or code != 0:
                    raise RuntimeError(f"{case['id']} zygote_py failed: kind={kind} code={code}")
            else:
                raise ValueError(mode)
            pass_s.append(pt)
            for task in workflow.tools(case):
                if task["after"] == n:
                    tool = task["name"]
                    execution.execute(
                        [tool, *workflow.tool_args(tool, task.get("stem", stem))],
                        job, task.get("timeout") or timeout,
                    )
        total_s = time.perf_counter() - t0
        pdf = job / (stem + ".pdf")
        observed = oracle.fingerprint(pdf, case)
        if strip_oracle(observed) != strip_oracle(expected_oracle):
            diffs = bench.differences(strip_oracle(expected_oracle), strip_oracle(observed))
            raise ValueError(f"{case['id']} {mode} oracle mismatch: {'; '.join(diffs)}")
    return dict(total_s=total_s, cpu_s=0.0, peak_kib=0, pass_s=pass_s)


def bench_base_cases(engine, fmt, base_report, cases, warmups, pairs, timeout):
    catalog = bench.catalog("full")
    env = {**os.environ, **execution.FIXED_ENV}
    results = {}
    with tempfile.TemporaryDirectory(prefix="bt-p10-srv-") as srv_tmp:
        sock = Path(srv_tmp) / "base.sock"
        srv = _start_zygote(engine, fmt, sock, env)
        parent_smaps = _read_smaps_rollup(srv.pid)
        try:
            for cid in cases:
                case = catalog[cid]
                expected = base_report["cases"][cid]["oracle"]
                labels = ("cold", "zygote_c", "zygote_py")

                def one(label, _):
                    return _run_base_case(case, engine, fmt, label, sock, expected, timeout)

                samples = paired_trials(labels, one, warmups=warmups, pairs=pairs, alternating=False)
                row = {
                    "passes": case["passes"],
                    "cold": metrics(samples["cold"]),
                    "zygote_c": metrics(samples["zygote_c"]),
                    "zygote_py": metrics(samples["zygote_py"]),
                    "zygote_c_vs_cold": comparison(samples, "zygote_c", baseline_key="cold"),
                    "zygote_py_vs_cold": comparison(samples, "zygote_py", baseline_key="cold"),
                    "samples": samples,
                }
                results[cid] = row
                c_ms = row["cold"]["median_s"] * 1000
                zc_ms = row["zygote_c"]["median_s"] * 1000
                zp_ms = row["zygote_py"]["median_s"] * 1000
                print(
                    f"[base] {cid:18s} ({case['passes']}p): "
                    f"cold={c_ms:6.1f}ms | zyg_c={zc_ms:6.1f}ms ({c_ms/zc_ms:.2f}x) | "
                    f"zyg_py={zp_ms:6.1f}ms ({c_ms/zp_ms:.2f}x)",
                    flush=True,
                )
        finally:
            bz.shutdown_socket(sock, timeout=2.0)
            srv.wait(timeout=5)
    return dict(parent_smaps_kib=parent_smaps, cases=results)


def bench_preambles(engine, fmt, warmups, pairs):
    mp = str(TOOLS_DIR / "bangtex-multipass")
    env = {**os.environ, **execution.FIXED_ENV}
    specs = [
        ("preamble-example", REPO_ROOT / "benchmarks/profiling/preamble-example", "bangtex.json", "main.tex", 2),
        ("scrartcl", REPO_ROOT / "benchmarks/profiling/phase7-examples/scrartcl", "pre.json", "main.tex", 3),
        ("thu-master-fandol", REPO_ROOT / "benchmarks/profiling/phase7-examples/thu-master-fandol", "pre.json", "main.tex", 3),
    ]
    out = {}
    for name, src_dir, cfg_name, main_name, passes in specs:
        if not src_dir.is_dir():
            continue
        with tempfile.TemporaryDirectory(prefix=f"bt-p10-pre-{name}-") as td:
            td = Path(td)
            proj = td / "proj"
            shutil.copytree(src_dir, proj)
            pcache = td / "pcache"
            zstate = td / "zstate"
            try:
                # Warm both cold preamble cache and zygote preamble supervisor once before timing
                base_cmd = [mp, "--engine", str(engine), "--format", str(fmt),
                            "--passes", str(passes), str(proj / main_name)]
                pre_cold_cmd = [mp, "--engine", str(engine), "--format", str(fmt),
                                "--passes", str(passes),
                                "--preamble-cache", str(pcache),
                                "--preamble-config", str(proj / cfg_name),
                                str(proj / main_name)]
                pre_zyg_cmd = [*pre_cold_cmd, "--zygote", str(zstate)]

                # Reference PDF from full cold build
                subprocess.run(base_cmd, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                ref_pdf = (proj / Path(main_name).with_suffix(".pdf")).read_bytes()

                # Prime caches
                subprocess.run(pre_cold_cmd, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run(pre_zyg_cmd, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

                labels = ("cold_full", "cold_preamble", "zygote_preamble")

                def one(label, _):
                    for ext in (".aux", ".log", ".out", ".toc", ".xdv", ".pdf", ".fls"):
                        (proj / (Path(main_name).stem + ext)).unlink(missing_ok=True)
                    cmd = {"cold_full": base_cmd, "cold_preamble": pre_cold_cmd, "zygote_preamble": pre_zyg_cmd}[label]
                    t0 = time.perf_counter()
                    res = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
                    elapsed = time.perf_counter() - t0
                    if label != "cold_full" and "preamble cache hit" not in res.stderr:
                        raise RuntimeError(f"{name} {label} missed preamble cache: {res.stderr}")
                    pdf_bytes = (proj / Path(main_name).with_suffix(".pdf")).read_bytes()
                    if pdf_bytes != ref_pdf:
                        raise RuntimeError(f"{name} {label} PDF byte mismatch vs cold_full")
                    return dict(total_s=elapsed, cpu_s=0.0, peak_kib=0)

                samples = paired_trials(labels, one, warmups=warmups, pairs=pairs, alternating=False)
                row = {
                    "passes": passes,
                    "cold_full": metrics(samples["cold_full"]),
                    "cold_preamble": metrics(samples["cold_preamble"]),
                    "zygote_preamble": metrics(samples["zygote_preamble"]),
                    "zygote_vs_cold_full": comparison(samples, "zygote_preamble", baseline_key="cold_full"),
                    "zygote_vs_cold_preamble": comparison(samples, "zygote_preamble", baseline_key="cold_preamble"),
                    "samples": samples,
                }
                out[name] = row
                cf = row["cold_full"]["median_s"] * 1000
                cp = row["cold_preamble"]["median_s"] * 1000
                zp = row["zygote_preamble"]["median_s"] * 1000
                print(
                    f"[preamble] {name:18s} ({passes}p): "
                    f"cold_full={cf:6.1f}ms | cold_pre={cp:6.1f}ms ({cf/cp:.2f}x) | "
                    f"zyg_pre={zp:6.1f}ms ({cf/zp:.2f}x vs full, {cp/zp:.2f}x vs cold_pre)",
                    flush=True,
                )
            finally:
                bz.stop_supervisor(zstate)
    return out


def bench_micro(engine, fmt):
    env = {**os.environ, **execution.FIXED_ENV}
    with tempfile.TemporaryDirectory(prefix="bt-p10-micro-") as td:
        td = Path(td)
        sock = td / "micro.sock"
        (td / "empty.tex").write_text("\\csname @@end\\endcsname\n")
        srv = _start_zygote(engine, fmt, sock, env)
        try:
            cmd = execution.xelatex_cmd(engine, "empty.tex", fmt, no_pdf=True)

            # 1. Pure fork+IPC latency on minimal job (20 runs after 2 warmups)
            def measure_empty(kind_name, n=20):
                vals = []
                for _ in range(n + 2):
                    t0 = time.perf_counter()
                    if kind_name == "cold":
                        subprocess.run(cmd, cwd=td, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                    elif kind_name == "zygote_c":
                        zcmd = [cmd[0], f"-zygote-socket={sock}", "-zygote-require", *cmd[1:]]
                        subprocess.run(zcmd, cwd=td, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                    else:
                        with open(os.devnull, "r+b") as dn:
                            k, c = bz.run_over_socket(sock, cmd, cwd=td, env=env,
                                                      stdin_fd=dn.fileno(), stdout_fd=dn.fileno(), stderr_fd=dn.fileno())
                        assert k == bz.RESP_EXITED and c == 0
                    vals.append((time.perf_counter() - t0) * 1000.0)
                return round(statistics.median(vals[2:]), 3)

            empty_cold_ms = measure_empty("cold", n=10)
            empty_zyg_c_ms = measure_empty("zygote_c", n=20)
            empty_zyg_py_ms = measure_empty("zygote_py", n=20)

            # 2. Measure CoW Private_Dirty of a live child during compilation (startup-page)
            cow_dir = td / "cow"
            cow_dir.mkdir()
            (cow_dir / "hold.tex").write_text(
                "\\documentclass{article}\\begin{document}\n"
                "Hello CoW measurement $\\int_0^1 x^2\\,dx$.\n"
                "\\newcount\\n\\n=0\\loop\\ifnum\\n<50000\\advance\\n1\\repeat\n"
                "\\end{document}\n"
            )
            parent_smaps = _read_smaps_rollup(srv.pid)
            child_smaps = {}
            hcmd = [str(engine), f"-zygote-socket={sock}", "-zygote-require",
                    "-progname=xelatex", f"-fmt={fmt}", "-interaction=nonstopmode",
                    "-no-pdf", "hold.tex"]
            p = subprocess.Popen(hcmd, cwd=cow_dir, env=env, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(100):
                # Find child of srv.pid
                try:
                    children = Path(f"/proc/{srv.pid}/task/{srv.pid}/children").read_text().split()
                except OSError:
                    children = []
                if children:
                    snap = _read_smaps_rollup(int(children[0]))
                    if snap.get("Private_Dirty", 0) > child_smaps.get("Private_Dirty", 0):
                        child_smaps = snap
                if p.poll() is not None:
                    break
                time.sleep(0.005)
            p.wait(timeout=10)

            # 3. 4-way concurrent throughput on startup-page (cold vs zygote_py)
            catalog = bench.catalog("full")
            case = catalog["startup-page"]
            conc_dirs = []
            for i in range(4):
                d = td / f"c{i}"
                d.mkdir()
                bench.prepare(case, d)
                conc_dirs.append(d)

            def run_4(use_zygote):
                def one_dir(d):
                    c = execution.xelatex_cmd(engine, case["main"], fmt, no_pdf=True)
                    if use_zygote:
                        with open(os.devnull, "r+b") as dn:
                            k, rc = bz.run_over_socket(sock, c, cwd=d, env=env,
                                                       stdin_fd=dn.fileno(), stdout_fd=dn.fileno(), stderr_fd=dn.fileno())
                        assert k == bz.RESP_EXITED and rc == 0
                    else:
                        subprocess.run(c, cwd=d, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                t0 = time.perf_counter()
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(one_dir, conc_dirs))
                return (time.perf_counter() - t0) * 1000.0

            run_4(False); run_4(True)  # warmup
            conc_cold = statistics.median([run_4(False) for _ in range(5)])
            conc_zyg = statistics.median([run_4(True) for _ in range(5)])

            print(
                f"[micro] empty job: cold={empty_cold_ms:.1f}ms | zyg_c={empty_zyg_c_ms:.2f}ms | "
                f"zyg_py={empty_zyg_py_ms:.2f}ms | 4-way conc: cold={conc_cold:.1f}ms zyg={conc_zyg:.1f}ms ({conc_cold/conc_zyg:.2f}x)",
                flush=True,
            )
            print(
                f"[memory] parent RSS={parent_smaps.get('Rss',0)} KiB | "
                f"child Rss={child_smaps.get('Rss',0)} KiB Pss={child_smaps.get('Pss',0)} KiB "
                f"Private_Dirty={child_smaps.get('Private_Dirty',0)} KiB Shared_Clean={child_smaps.get('Shared_Clean',0)} KiB",
                flush=True,
            )
            return dict(
                empty_cold_ms=empty_cold_ms,
                empty_zygote_c_ms=empty_zyg_c_ms,
                empty_zygote_py_ms=empty_zyg_py_ms,
                concurrent_4_cold_ms=round(conc_cold, 2),
                concurrent_4_zygote_py_ms=round(conc_zyg, 2),
                concurrent_4_speedup=round(conc_cold / conc_zyg, 2),
                parent_smaps_kib=parent_smaps,
                child_smaps_kib=child_smaps,
            )
        finally:
            bz.shutdown_socket(sock, timeout=2.0)
            srv.wait(timeout=5)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=6)
    p.add_argument("--warmups", type=int, default=1)
    p.add_argument("--timeout", type=int, default=240)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p)

    reset_bangtex_env(fixed=True)
    engine = bench.executable(args.engine)
    fmt = args.format.resolve(strict=True)
    base = load_json(args.baseline)
    catalog = bench.catalog("full")
    env_info = bench.environment(engine, fmt, {cid: catalog[cid] for cid in BASE_CASES})
    validate_baseline(base, env_info)

    micro = bench_micro(engine, fmt)
    base_res = bench_base_cases(engine, fmt, base, BASE_CASES, args.warmups, args.pairs, args.timeout)
    pre_res = bench_preambles(engine, fmt, args.warmups, args.pairs)

    report = dict(
        environment=dict(
            engine=str(engine),
            engine_sha256=env_info["engine_sha256"],
            format=str(fmt),
            format_sha256=env_info["format_sha256"],
            cpu_affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
        ),
        pairs=args.pairs,
        warmups=args.warmups,
        micro=micro,
        base=base_res,
        preambles=pre_res,
    )
    write_json_atomic(args.output, report)
    print(f"Wrote {args.output}", flush=True)


if __name__ == "__main__":
    main()
