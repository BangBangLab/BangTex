"""Compare format failures, diagnostics, recovery and outputs in the same directory."""

import argparse
import gzip
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from common import bench, execution, require_new_output, write_json_atomic
from test_support import corrupt_format_variants, corrupt_gzip_crc, pack_gzip_format


def variants(good):
    base = corrupt_format_variants(good)
    raw = base["plain"]
    for name, status in (
        ("plain", 0),
        ("bad-header", 1),
        ("bad-header-and-crc", 1),
        ("bad-version", 1),
        ("deflate-header", 1),
        ("crc", 1),
        ("trailer", 1),
        ("empty", 1),
        ("members", 0),
        ("unused-bad-member", 0),
    ):
        yield name, base[name], status
    for offset in (8, 1 << 20, 2 << 20, 3 << 20, len(good) // 2, len(good) - 512):
        yield f"short-{offset}", good[:offset], 1
    for offset in ((2 << 20) - 1, 2 << 20, (2 << 20) + 1, 17760968, 29433464, len(raw) - 64):
        yield f"crc-{offset}", corrupt_gzip_crc(pack_gzip_format(raw[:offset])) + pack_gzip_format(raw[offset:]), 1
    yield "recovery", good, 0


def run(job, engine, enabled, status, absolute=False):
    for ext in ("aux", "xdv", "log", "fls"):
        (job / f"main.{ext}").unlink(missing_ok=True)
    env = execution.clean_env({"TEXFORMATS": ".",
                               "BANGTEX_FMT_PREFETCH": "1" if enabled else "0"}, fixed=True)
    fmt = job / "current.fmt" if absolute else "current"
    res = subprocess.run(execution.xelatex_cmd(engine, "main.tex", fmt, no_pdf=True,
                                               extra=("-recorder",)),
                         env=env, cwd=job, stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    files = {ext: bench.digest(job / f"main.{ext}") for ext in ("aux", "xdv", "log")
             if (job / f"main.{ext}").exists()}
    if res.returncode != status or (status and files) or (not status and "xdv" not in files):
        raise ValueError((res, files))
    recorder = job / "main.fls"
    return (res.stdout, res.stderr.replace(os.fsencode(engine) + b": ", b"bangtex: "), files,
            recorder.read_bytes() if recorder.exists() else None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", required=True, type=Path)
    p.add_argument("--engine", required=True, type=Path)
    p.add_argument("--format", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    require_new_output(args.output, p)
    before, engine = bench.executable(args.before), bench.executable(args.engine)
    results = {}
    with tempfile.TemporaryDirectory() as temp:
        job = Path(temp)
        (job / "main.tex").write_bytes((bench.ROOT / "synthetic/startup-page/main.tex").read_bytes())
        for name, fmt, status in variants(args.format.read_bytes()):
            (job / "current.fmt").write_bytes(fmt)
            ref = run(job, before, False, status)
            on = run(job, engine, True, status)
            if ref != on:
                raise ValueError(f"{name}: {ref!r} != {on!r}")
            # A fully qualified -fmt also exercises speculative startup.
            # Compare each spelling separately because TeX prints the path.
            explicit = run(job, before, False, status, absolute=True)
            if explicit != run(job, engine, True, status, absolute=True):
                raise ValueError(f"{name}: absolute format lookup changed")
            message = (ref[0] + ref[1]).decode(errors="replace")
            results[name] = dict(status=status, sha256=hashlib.sha256(fmt).hexdigest(),
                                 diagnostic=message.splitlines()[-1] if status else None, files=ref[2])
            print(name, results[name]["diagnostic"], flush=True)
    write_json_atomic(args.output, results)


if __name__ == "__main__":
    main()
