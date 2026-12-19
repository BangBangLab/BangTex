"""Compare a converged single PDF pass under two engines sharing an audited format."""

import argparse
from contextlib import ExitStack
from pathlib import Path
import shutil
import tempfile
import time

from common import (bench, comparison, paired_trials, require_new_output,
                    reset_bangtex_env, write_json_atomic)
from phase11_preamble import (base_env, bz, pre, run_multipass_engine,
                              sha256_file, split_audited_preamble, stage_case)


def measure(name, cases, engines, fmt, pairs, env):
    with tempfile.TemporaryDirectory(prefix="bt-args-") as td, ExitStack() as cleanup:
        root = Path(td)
        source = root / "source"
        main, prefix, passes, tools = stage_case(name, cases, source, None)
        doc, cfg = split_audited_preamble(source, main, prefix)
        snapshot, _ = pre.materialize(engines["before"], fmt, doc, cfg, root / "cache")
        seed = run_multipass_engine(source, engines["before"], snapshot,
                                    main, "", passes, tools, env)
        expected = sha256_file(seed)
        aux = None
        sockets = {}
        for key, exe in engines.items():
            directory = root / key
            info = bz.ensure_zygote(directory, engine=str(exe), fmt=snapshot,
                                    progname="xelatex", env=env, idle_timeout=300)
            cleanup.callback(bz.stop_supervisor, directory)
            sockets[key] = info["socket"]

        def run(key, _):
            nonlocal aux
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                job = Path(tmp)
                shutil.copytree(source, job, dirs_exist_ok=True)
                (job / seed.name).unlink()
                start = time.monotonic()
                pdf = run_multipass_engine(job, engines[key], snapshot, main, "", 1, [],
                                           env, zygote_sock=sockets[key])
                total = time.monotonic() - start
                if sha256_file(pdf) != expected:
                    raise ValueError(f"{name} {key}: different PDF")
                hashes = {str(p.relative_to(job)): sha256_file(p) for p in job.rglob("*")
                          if p.suffix in (".aux", ".out", ".nav", ".snm", ".toc", ".bbl")}
                if aux is not None and aux != hashes:
                    raise ValueError(f"{name} {key}: different auxiliary files")
                aux = hashes
                return {"total_s": total}

        samples = paired_trials(engines, run, pairs=pairs)
        return dict(samples=samples, pdf=expected, aux=aux,
                    comparison=comparison(samples, "macro"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--macro", type=Path, required=True)
    parser.add_argument("--format", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--case", action="append", required=True)
    args = parser.parse_args()
    require_new_output(args.output, parser)
    if args.pairs < 2 or args.pairs % 2:
        parser.error("use a positive even pair count")
    engines = {"before": args.before.resolve(strict=True), "macro": args.macro.resolve(strict=True)}
    fmt = args.format.resolve(strict=True)
    cases = bench.select(bench.catalog("full"), args.case)
    reset_bangtex_env(fixed=True)
    env = base_env()
    report = dict(engines={k: sha256_file(v) for k, v in engines.items()},
                  format_sha256=sha256_file(fmt), cases={})
    for name in cases:
        result = measure(name, cases, engines, fmt, args.pairs, env)
        print(name, result["comparison"], flush=True)
        report["cases"][name] = result
        write_json_atomic(args.output, report)


if __name__ == "__main__":
    main()
