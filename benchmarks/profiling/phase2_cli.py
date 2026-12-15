"""Time complete multipass CLI processes, including verification and publication."""

import argparse
from pathlib import Path
import tempfile

from common import (TOOL, bench, load_json, materialize, multipass_cmd, oracle_digest,
                    paired_trials, require_new_output, tool_digests, validate_baseline,
                    write_json_atomic)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=bench.ROOT / "baselines/phase0-linux.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    engine = bench.executable(args.engine)
    fmt = args.format.resolve(strict=True)
    base = load_json(args.baseline)
    cases = bench.select(bench.catalog(), ["startup-page", "ams-guide", "bibtex-citations"])
    env = bench.environment(engine, fmt, cases)
    try:
        validate_baseline(base, env, fields=("format_sha256",))
    except ValueError as exc:
        parser.error(str(exc))
    report = dict(environment=env, tool_sha256=bench.digest(TOOL), tools=tool_digests(TOOL),
                  baseline_sha256=bench.digest(args.baseline), cases={})
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        hit = root / "hit"
        plain = materialize(fmt, hit)
        report.update(plain_bytes=plain.stat().st_size, plain_sha256=bench.digest(plain))
        for key, case in cases.items():
            ref = base["cases"][key]

            def one(label, _):
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    job = Path(tmp) / "project"
                    job.mkdir()
                    inputs = bench.prepare(case, job)
                    cache = None if label == "gzip" else (hit if label == "hit" else Path(tmp) / "miss")
                    argv = multipass_cmd(case, job, tool=TOOL, engine=engine, fmt=fmt,
                                         format_cache=cache)
                    doc = job / case["main"]
                    step = bench.execute(argv, root, 240)
                    if "warning: format cache unavailable" in step.output:
                        raise ValueError("unexpected cache fallback")
                    if label == "miss" and not (cache / plain.relative_to(hit)).is_file():
                        raise ValueError("cache entry missing")
                    oracle = bench.fingerprint(doc.with_suffix(".pdf"), case)
                    if inputs != ref["inputs_sha256"] or oracle != ref["oracle"]:
                        raise ValueError(f"{key} inputs or {bench.differences(ref['oracle'], oracle)}")
                    return dict(wall_s=step.seconds, cpu_s=step.user + step.system,
                                peak_kib=step.peak_kib)

            samples = paired_trials(("gzip", "miss", "hit"), one, warmups=1, pairs=3,
                                    alternating=False)
            report["cases"][key] = dict(samples=samples, oracle_sha256=oracle_digest(ref["oracle"]))
            print(key, "matched", flush=True)
            write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
