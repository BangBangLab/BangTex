"""Compare gzip and plain .fmt inputs with only their Linux page cache controlled."""

import argparse
import ctypes
import mmap
import os
from pathlib import Path
import shutil
import statistics
import tempfile
import time

from common import (bench, load_json, materialize, paired_trials, require_new_output,
                    validate_baseline, write_json_atomic)
from ablation import trial


def condition_pages(path, cold):
    with path.open("rb") as f:
        if cold:
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        else:
            while f.read(1024 * 1024):
                pass
        size = path.stat().st_size
        vec = (ctypes.c_ubyte * ((size + mmap.PAGESIZE - 1) // mmap.PAGESIZE))()
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY) as mapping:
            ptr = ctypes.addressof(ctypes.c_char.from_buffer(mapping))
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.mincore(ctypes.c_void_p(ptr), ctypes.c_size_t(size), vec):
                raise OSError(ctypes.get_errno(), "mincore")
    return {"resident": sum(x & 1 for x in vec), "pages": len(vec)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=4)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    if args.pairs < 2 or args.pairs % 2:
        parser.error("use a positive even pair count")
    base = load_json(args.baseline)
    engine, source = bench.executable(args.engine), args.format.resolve(strict=True)
    cases = bench.select(bench.catalog(), ["startup-page", "ams-guide"])
    current = bench.environment(engine, source, cases)
    try:
        validate_baseline(base, current,
                          fields=("engine_sha256", "format_sha256", "font_inventory_sha256", "cpu", "fixed_env"))
    except ValueError as exc:
        parser.error(str(exc))
    report = {"engine_sha256": current["engine_sha256"], "format_sha256": current["format_sha256"],
              "baseline_sha256": bench.digest(args.baseline), "pairs": args.pairs,
              "protocol": "mincore on private format copy before first pass only; later passes natural",
              "cases": {}}
    with tempfile.TemporaryDirectory(prefix="xetex-format-ab-") as tmp:
        root = Path(tmp)
        gz = root / "reference.fmt"
        shutil.copyfile(source, gz)
        t = time.perf_counter()
        plain = materialize(gz, root / "cache")
        report["prepare_s"] = time.perf_counter() - t
        t = time.perf_counter()
        materialize(gz, root / "cache")
        report["validate_hit_s"] = time.perf_counter() - t
        formats = {"gzip": gz, "plain": plain}
        report["bytes"] = {k: v.stat().st_size for k, v in formats.items()}
        for key, case in cases.items():
            case_data = report["cases"][key] = {}
            ref = base["cases"][key]
            for cold in (False, True):
                cond = case_data["cold" if cold else "warm"] = {}

                def one(label, _):
                    fmt = formats[label]
                    pages = condition_pages(fmt, cold)
                    sample = trial(case, engine, fmt, ref, [], 240)
                    return {"pages_before": pages, "wall_s": sample["wall_s"],
                            "pass_wall_s": sample["pass_wall_s"]}

                samples = cond["samples"] = paired_trials(("gzip", "plain"), one, warmups=0, pairs=args.pairs)
                cond["residency_verified"] = all(s["pages_before"]["resident"] ==
                    (0 if cold else s["pages_before"]["pages"]) for v in samples.values() for s in v)
                cond["median_s"] = {k: statistics.median(s["wall_s"] for s in v)
                                    for k, v in samples.items()}
                print(key, "cold" if cold else "warm", cond["residency_verified"], cond["median_s"], flush=True)
            case_data["oracle_matched"] = True
    write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
