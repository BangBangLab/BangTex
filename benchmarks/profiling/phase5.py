"""Validate BangTex configurations and run paired, same-host PDF measurements."""

import argparse
import gzip
import os
from pathlib import Path
import re
import shlex
import shutil
import tempfile

from common import (bench, charge_fmt_cache, comparison, execution, is_improvement, is_regression,
                    load_json as load, materialize, metrics, oracle_digest, paired_trials,
                    require_new_output, reset_bangtex_env, tool_digests, validate_baseline,
                    validate_positive_finite, workflow, write_json_atomic as write)
from fmt_trials import condition_pages
from phase2 import PROJECTS, checked
import phase4_workflow


HOLDOUT = "class-design line-numbering calc-tables legal-contract log-plot".split()
LIMITED = ["startup-page", "macro-expansion", "thu-dissertation", "ieee-paper"] + HOLDOUT
FACTORS = {"index": ("original", "default"), "prefetch": ("default", "prefetch"),
           "plain": ("default", "plain"), "native": ("default", "prefetch")}
NATIVE = r"""\documentclass{article}
\usepackage{fontspec}
\setmainfont{XITS}
\newfontfamily\otherfont{Liberation Mono}[Color=CC2200]
"""
BODY = r"""\begin{document}
Native font reload. Office fi fl. {\otherfont Second face.}
\end{document}
"""


def build_info(path):
    fields = dict(re.findall(r"^(CC|CXX|CFLAGS|CXXFLAGS|LDFLAGS|bangtex_cv_fmt_prefetch)='?([^'\n]*)",
                             path.read_text(), re.M))
    for name in ("CC", "CXX"):
        fields[name + "_version"] = bench.command_text([*shlex.split(fields[name]),
                                                       "--version"]).splitlines()[0]
    fields["config_sha256"] = bench.digest(path)
    return fields


def metadata(args, cases):
    env = bench.environment(args.engine, args.format, cases)
    base = load(args.baseline)
    validate_baseline(base, env, check_tools=True)
    driver = Path(args.engine).with_name("xdvipdfmx")
    if bench.digest(driver) != bench.digest(Path(shutil.which("xdvipdfmx"))):
        raise ValueError("PDF and split drivers differ")
    with args.format.open("rb") as stream:
        if stream.read(2) != b"\x1f\x8b":
            raise ValueError("supply the matching private gzip format")
    return dict(schema=1, command=args.command, host=args.host_id, environment=env,
                build=build_info(args.config_log), driver_sha256=bench.digest(driver),
                cpu_affinity=sorted(os.sched_getaffinity(0)), complete=False,
                baseline_sha256=bench.digest(args.baseline), cases={}), base


def switches(label):
    reset_bangtex_env({
        "BANGTEX_FAST_LSR": "0" if label == "original" else "1",
        "BANGTEX_FMT_PREFETCH": "1" if label == "prefetch" else "0",
    })


def pages(path, cold):
    for _ in range(3):
        count = condition_pages(path, cold)
        if count["resident"] == (0 if cold else count["pages"]):
            return count
    raise ValueError(f"{path}: unverified page residency {count}")


def score(samples):
    for runs in samples.values():
        if len(runs) != 6:
            raise ValueError("need six positive, finite timings per variant")
        validate_positive_finite((s["total_s"] for s in runs),
                                 "need six positive, finite timings per variant")
    scores = {}
    for label, (before, after) in FACTORS.items():
        if label == "native" or before not in samples or after not in samples:
            continue
        pair = {"before": samples[before], "candidate": samples[after]}
        diff = comparison(pair, "candidate")
        diff["faster"] = is_improvement(diff)
        diff["recheck"] = is_regression(diff)
        scores[label] = diff
    if not scores:
        raise ValueError("no comparable variants")
    return scores


def native_setup(args, root):
    # Make a second, real gzip format with two native fonts. Match the body
    # line numbers, and keep the same job name in the unprecompiled control.
    switches("default")
    (root / "main.tex").write_text(NATIVE + BODY)
    bench.execute(execution.xelatex_cmd(args.engine, "main.tex", args.format), root, args.timeout)
    case = dict(main="main.tex", passes=1, id="native-font", suite="synthetic",
                expect_text=["Native font reload.", "Second face."])
    ref = oracle_digest(bench.fingerprint(root / "main.pdf", case))
    (root / "dump.tex").write_text(NATIVE + "\n\\dump\n")
    local = root / "xelatex.fmt"
    shutil.copyfile(args.format, local)
    bench.execute(execution.xelatex_cmd(args.engine, "dump.tex", ini=True,
                                        extra=("-jobname=native", "&xelatex")),
                  root, args.timeout)
    fmt = root / "native.fmt"
    with gzip.open(fmt) as stream:
        stream.read()
    return case, fmt, ref


def sample(case, args, fmt, label, root, ref):
    switches(label)
    if label == "plain":
        # Charge the caller for checking a warm, already prepared snapshot.
        fmt, prep = charge_fmt_cache(fmt, root / "cache", root, args.timeout)
    if args.factor == "native":
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            job = Path(tmp)
            (job / "main.tex").write_text("\n" * NATIVE.count("\n") + BODY)
            raw, pdf = workflow.recipe(case, job, args, args.engine, fmt, bench.execute)
            if oracle_digest(bench.fingerprint(pdf, case)) != ref:
                raise ValueError("native format differs from full compilation")
            return dict(total_s=raw["total_s"], cpu_s=raw["cpu_user_s"] + raw["cpu_system_s"],
                        peak_kib=raw["peak_kib"])
    raw = checked(case, args, ref, args.engine, fmt)
    record = dict(total_s=raw["total_s"], cpu_s=sum(s["cpu_s"] for s in raw["steps"]),
                  peak_kib=max(s["peak_kib"] for s in raw["steps"]),
                  steps_s=[s["wall_s"] for s in raw["steps"]])
    if label == "plain":
        record["verify_s"] = prep.seconds
        record["total_s"] += prep.seconds
        record["cpu_s"] += prep.user + prep.system
        record["peak_kib"] = max(record["peak_kib"], prep.peak_kib)
    return record


def trials(args, root, case, ref, fmt, labels, plain=None):
    def one(label, _):
        count = pages(fmt, args.cold)
        plain_count = pages(plain, True) if label == "plain" and args.cold else None
        run = sample(case, args, fmt, label, root, ref)
        run["pages_before"] = count
        if plain_count:
            run["plain_pages_before"] = plain_count
        return run

    samples = paired_trials(labels, one, warmups=1, pairs=6,
                            on_round=lambda i: print(case["id"], i, flush=True))
    native = args.factor == "native"
    return dict(inputs_sha256=oracle_digest([NATIVE, BODY]) if native else ref["inputs_sha256"],
                oracle_sha256=ref if native else oracle_digest(ref["oracle"]),
                samples=samples, summary={k: metrics(v) for k, v in samples.items()},
                comparisons=score(samples))


def timing(args):
    native = args.factor == "native"
    wrapper = args.factor == "workflow"
    if (wrapper and args.cold) or (native and args.case):
        raise ValueError("workflow uses natural residency and native uses its own input")
    ids = phase4_workflow.CASES if wrapper else (LIMITED if args.limited else PROJECTS + HOLDOUT)
    if wrapper and not set(args.case or []) <= set(ids):
        raise ValueError("select a reviewed multipass project")
    cases = {} if native else bench.select(bench.catalog("full"), args.case or ids)
    report, baseline = metadata(args, cases)
    labels = FACTORS.get(args.factor, ("original", "default", "prefetch", "plain"))
    if "prefetch" in labels and report["build"].get("bangtex_cv_fmt_prefetch") != "yes":
        raise ValueError("this configuration has no prefetch support")
    report.update(factor=args.factor, recheck=args.recheck, warmups=1, pairs=6,
                  residency="natural" if wrapper else ("cold" if args.cold else "warm"),
                  order="forward/reverse", variants=list(labels) if not wrapper else None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plain = None
        if native:
            case, fmt, ref = native_setup(args, root)
            cases = {case["id"]: case}
            report["native_format_sha256"] = bench.digest(fmt)
        else:
            fmt = root / "private.fmt"
            shutil.copyfile(args.format, fmt)
            if not wrapper and "plain" in labels:
                plain = materialize(fmt, root / "cache")
                report["plain_sha256"] = bench.digest(plain)
            if wrapper:
                report["tool_sha256"] = bench.digest(phase4_workflow.TOOL)
                report["tools"] = tool_digests(phase4_workflow.TOOL)
        for key, case in cases.items():
            if not native:
                ref = baseline["cases"][key]
            if wrapper:
                data = phase4_workflow.trials(case, args, ref)
            else:
                data = trials(args, root, case, ref, fmt, labels, plain)
            report["cases"][key] = data
            write(args.output, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("timing", "matrix", "edits", "report"):
        p = sub.add_parser(name)
        p.add_argument("--output", type=Path, required=True)
        if name == "report":
            p.add_argument("reports", nargs="+", type=Path)
            continue
        p.add_argument("--engine", required=True)
        p.add_argument("--format", type=Path, required=True)
        p.add_argument("--baseline", type=Path, required=True, help="local successful full PDF reference")
        p.add_argument("--host-id", required=True, help="stable distinct machine label")
        p.add_argument("--config-log", type=Path, required=True, help="Web2C config.log of this engine")
        p.add_argument("--timeout", type=int, default=240)
        if name == "matrix":
            p.add_argument("--quick-only", action="store_true")
            p.add_argument("--reference-dir", type=Path, required=True)
            p.add_argument("--check-dir", type=Path, required=True)
            p.add_argument("--verify-existing", action="store_true")
        else:
            p.add_argument("--case", action="append")
        if name == "timing":
            p.add_argument("--factor", choices=[*FACTORS, "all", "workflow"], default="all")
            p.add_argument("--limited", action="store_true")
            p.add_argument("--cold", action="store_true")
            p.add_argument("--recheck", action="store_true")
        if name == "edits":
            p.add_argument("--probe", required=True)
            p.add_argument("--traces", type=Path, required=True)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.command == "report":
        from phase5_checks import merge
        result = merge(args.reports)
    else:
        reset_bangtex_env()
        args.engine = bench.executable(args.engine)
        args.format = args.format.resolve(strict=True)
        args.mode = "pdf"
        if args.command == "timing":
            result = timing(args)
        elif args.command == "matrix":
            from phase5_checks import matrix
            result = matrix(args)
        else:
            from phase6 import edits
            result = edits(args)
    result["complete"] = True
    write(args.output, result)


if __name__ == "__main__":
    main()
