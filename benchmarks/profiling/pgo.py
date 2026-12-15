"""Build and evaluate a GCC interpreter-only PGO variant of a reference build."""

import argparse
from pathlib import Path
import statistics
import subprocess

from common import (bench, load_json, paired_trials, require_new_output,
                    reset_bangtex_env, write_json_atomic)
from ablation import trial


TRAIN = ("macro-expansion", "ams-guide", "mixed-bidi", "column-floats")
HOLDOUT = ("chess-lecture", "exam-table", "startup-page")
MK = Path(__file__).with_suffix(".mk").resolve()


def write_json(path, value):
    require_new_output(path)
    write_json_atomic(path, value)


def build(args, cases, refs):
    out = args.work
    out.mkdir(parents=True)
    if any(c.isspace() for c in str(out)):
        raise ValueError("the Web2C make rules require a path without whitespace")
    profiles = out / "profiles"
    profiles.mkdir()
    (out / "xdvipdfmx").symlink_to(bench.executable("xdvipdfmx"))
    binary_name = "bangtex" if args.control.name == "bangtex" else "xetex"
    opt = f"-O{args.opt_level} " if args.opt_level else ""

    def make(log, *targets):
        with (out / log).open("x") as handle:
            subprocess.run(["make", "-s", "-j2", "-o", "Makefile", "-f", "Makefile",
                            "-f", str(MK), f"PGO_OUT={out}", f"PGO_BIN={binary_name}", *targets], cwd=args.web2c,
                           stdout=handle, stderr=subprocess.STDOUT, check=True)

    make("check-link.log", "pgo-check-link")
    # build.sh strips the ordinary executable by default. Compare like with
    # like, then record the hash of the exact binary the installer will copy.
    if args.strip:
        subprocess.run(["strip", out / "control"], check=True)
    control_hash = bench.digest(out / "control")
    if control_hash != bench.digest(args.control):
        raise ValueError("relinked control differs from the reference binary; refusing to mix builds")
    make("instrument.log", f"PGO_CFLAGS={opt}-fprofile-generate={profiles}",
         "PGO_LFLAGS=-fprofile-generate", "pgo-link")
    exe = out / binary_name
    trained = {}
    for key in TRAIN:
        trial(cases[key], str(exe), args.fmt, refs[key], [], 240)
        trained[key] = refs[key]["inputs_sha256"]
    data = sorted(profiles.rglob("*.gcda"))
    if (len(data) != 2 or
            not all(any(p.name.endswith(f"{tu}.gcda") and p.stat().st_size for p in data)
                    for tu in ("xetex-xetex0", "xetex-xetexini"))):
        raise ValueError(f"did not collect both interpreter profiles: {data}")
    make("use.log", f"PGO_CFLAGS={opt}-fprofile-use={profiles} -Werror=missing-profile -Werror=coverage-mismatch",
         "pgo-link")
    if args.strip:
        subprocess.run(["strip", exe], check=True)
    write_json(out / "build.json", {
        "compiler": bench.command_text(["gcc", "--version"]).splitlines()[0],
        "binary_name": binary_name, "opt_level": args.opt_level or "inherited",
        "stripped": args.strip, "baseline_sha256": bench.digest(args.baseline),
        "control_sha256": control_hash, "candidate_sha256": bench.digest(exe),
        "format_sha256": bench.digest(args.fmt), "training_inputs": trained,
        "profile_bytes": {p.name.rsplit("#", 1)[-1]: p.stat().st_size for p in data},
        "profile_sha256": {p.name.rsplit("#", 1)[-1]: bench.digest(p) for p in data},
    })


def compare(args, cases, refs):
    receipt = load_json(args.work / "build.json")
    exe = args.work / receipt.get("binary_name", "xetex")
    if (receipt["control_sha256"] != bench.digest(args.control) or
            receipt["candidate_sha256"] != bench.digest(exe) or
            receipt["format_sha256"] != bench.digest(args.fmt)):
        raise ValueError("build provenance or format changed")
    if args.pairs < 2 or args.pairs % 2 or args.output.exists():
        raise ValueError("positive even pair count and new output path required")
    if set(HOLDOUT).intersection(receipt["training_inputs"]):
        raise ValueError("holdout overlaps training")
    report = {**receipt, "scope": ["xetex0.c", "xetexini.c"], "pairs": args.pairs,
              "baseline_sha256": bench.digest(args.baseline), "holdout": {}}
    engines = {"control": args.control, "pgo": exe}
    if args.compare_pgo:
        before = load_json(args.compare_pgo / "build.json")
        for key in ("control_sha256", "compiler", "format_sha256", "training_inputs"):
            if before[key] != receipt[key]:
                raise ValueError(f"PGO builds differ in {key}")
        first = Path(bench.executable(args.compare_pgo / before["binary_name"]))
        if (before["opt_level"], receipt["opt_level"]) != ("2", "3") or bench.digest(first) != before["candidate_sha256"]:
            raise ValueError("expected intact O2/PGO and O3/PGO candidates")
        report["before_pgo"] = before
        engines = {"O2_PGO": first, "O3_PGO": exe}
    for key in HOLDOUT:
        def one(label, _):
            result = trial(cases[key], str(engines[label]), args.fmt, refs[key], [], 240)
            print(f"{key} {label}: {result['wall_s']:.3f}s", flush=True)
            return result["wall_s"]

        samples = paired_trials(engines, one, warmups=0, pairs=args.pairs)
        report["holdout"][key] = {"inputs_sha256": refs[key]["inputs_sha256"],
                                  "oracle_matched": True, "samples_s": samples,
                                  "median_s": {k: statistics.median(v) for k, v in samples.items()}}
    write_json(args.output, report)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["build", "compare"])
    p.add_argument("--web2c", type=Path, required=True, help="configured reference Web2C build directory")
    p.add_argument("--control", type=Path, required=True)
    p.add_argument("--fmt", type=Path, required=True)
    p.add_argument("--work", type=Path, required=True, help="new directory for the build")
    p.add_argument("--baseline", type=Path, default=bench.ROOT / "baselines/repo-bc89c789-linux.json")
    p.add_argument("--pairs", type=int, default=4)
    p.add_argument("--opt-level", choices=("2", "3"), help="build: optimization level of the two interpreter objects")
    p.add_argument("--strip", action="store_true",
                   help="build: strip the relinked control and final candidate as build.sh does")
    p.add_argument("--compare-pgo", type=Path, help="compare O2/PGO from this workdir with O3/PGO in --work")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    args.control = Path(bench.executable(args.control))
    for name in ("web2c", "fmt", "work"):
        setattr(args, name, getattr(args, name).resolve())
    baseline = load_json(args.baseline)
    if baseline["errors"] or baseline["mode"] != "pdf" or bench.digest(args.fmt) != baseline["environment"]["format_sha256"]:
        p.error("need a valid PDF reference and matching format")
    if args.command == "compare" and not args.output:
        p.error("compare requires --output")
    reset_bangtex_env()
    (build if args.command == "build" else compare)(args, bench.catalog(), baseline["cases"])


if __name__ == "__main__":
    main()
