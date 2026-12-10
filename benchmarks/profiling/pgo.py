"""Build and evaluate a GCC interpreter-only PGO variant of a reference build."""

import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess

from ablation import bench, trial


TRAIN = ("macro-expansion", "ams-guide", "mixed-bidi", "column-floats")
HOLDOUT = ("chess-lecture", "exam-table", "startup-page")
MK = Path(__file__).with_suffix(".mk").resolve()


def write_json(path, value):
    with path.open("x") as handle:
        json.dump(value, handle, indent=2)
        handle.write("\n")


def build(args, cases, refs):
    out = args.work
    out.mkdir(parents=True)
    if any(c.isspace() for c in str(out)):
        raise ValueError("the Web2C make rules require a path without whitespace")
    profiles = out / "profiles"
    profiles.mkdir()
    (out / "xdvipdfmx").symlink_to(bench.executable("xdvipdfmx"))

    def make(log, *targets):
        with (out / log).open("x") as handle:
            subprocess.run(["make", "-s", "-j2", "-o", "Makefile", "-f", "Makefile",
                            "-f", str(MK), f"PGO_OUT={out}", *targets], cwd=args.web2c,
                           stdout=handle, stderr=subprocess.STDOUT, check=True)

    make("check-link.log", "pgo-check-link")
    control_hash = bench.digest(out / "control")
    if control_hash != bench.digest(args.control):
        raise ValueError("relinked control differs from the reference binary; refusing to mix builds")
    make("instrument.log", f"PGO_CFLAGS=-fprofile-generate={profiles}",
         "PGO_LFLAGS=-fprofile-generate", "pgo-link")
    exe = out / "xetex"
    trained = {}
    for key in TRAIN:
        trial(cases[key], str(exe), args.fmt, refs[key], [], 240)
        trained[key] = refs[key]["inputs_sha256"]
    data = sorted(profiles.rglob("*.gcda"))
    if (len(data) != 2 or
            not all(any(p.name.endswith(f"{tu}.gcda") and p.stat().st_size for p in data)
                    for tu in ("xetex-xetex0", "xetex-xetexini"))):
        raise ValueError(f"did not collect both interpreter profiles: {data}")
    make("use.log", f"PGO_CFLAGS=-fprofile-use={profiles} -Werror=missing-profile -Werror=coverage-mismatch",
         "pgo-link")
    write_json(out / "build.json", {
        "compiler": bench.command_text(["gcc", "--version"]).splitlines()[0],
        "control_sha256": control_hash, "candidate_sha256": bench.digest(exe),
        "format_sha256": bench.digest(args.fmt), "training_inputs": trained,
        "profile_bytes": {p.name.rsplit("#", 1)[-1]: p.stat().st_size for p in data},
    })


def compare(args, cases, refs):
    receipt = json.loads((args.work / "build.json").read_text())
    exe = args.work / "xetex"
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
    for key in HOLDOUT:
        engines = {"control": args.control, "pgo": exe}
        samples = {label: [] for label in engines}
        for i in range(args.pairs):
            for label in (("control", "pgo") if i % 2 == 0 else ("pgo", "control")):
                result = trial(cases[key], str(engines[label]), args.fmt, refs[key], [], 240)
                samples[label].append(result["wall_s"])
                print(f"{key} {label}: {result['wall_s']:.3f}s", flush=True)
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
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    for name in ("web2c", "control", "fmt", "work"):
        setattr(args, name, getattr(args, name).resolve())
    baseline = json.loads(args.baseline.read_text())
    if baseline["errors"] or baseline["mode"] != "pdf" or bench.digest(args.fmt) != baseline["environment"]["format_sha256"]:
        p.error("need a valid PDF reference and matching format")
    if args.command == "compare" and not args.output:
        p.error("compare requires --output")
    os.environ.pop("XETEX_CACHE_FAILED_TFM", None)
    (build if args.command == "build" else compare)(args, bench.catalog(), baseline["cases"])


if __name__ == "__main__":
    main()
