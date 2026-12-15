"""Check saved XJTU outputs outside the timed run and compare paired samples."""

import argparse
import itertools
from pathlib import Path
import re
import statistics
import subprocess
import sys

from common import bench, load_json as read, oracle, require_new_output, validate_positive_finite
from texbang_xjtu import CHAPTER, ENGINES, MARKER, STAGES, write


def score(samples):
    """Round zero warms the host. Each measured round contains all three builds."""
    if len(samples) != 7 or any(set(row) != set(ENGINES) for row in samples):
        raise ValueError("Expected one warmup and six three-way comparisons")
    validate_positive_finite((t for row in samples for t in row.values()), "Invalid time")
    result = {}
    for key in ENGINES:
        times = [row[key] for row in samples[1:]]
        result[key] = dict(median_s=statistics.median(times), stdev_s=statistics.stdev(times))
    for key in ("plain", "previous"):
        baseline = result[key]["median_s"]
        candidate = result["candidate"]["median_s"]
        result[f"vs_{key}"] = dict(saved_pct=100 * (baseline - candidate) / baseline,
                                   wins=sum(row["candidate"] < row[key] for row in samples[1:]))
    return result


def inspect(folder, stage):
    chapter = stage == "chapter"
    pdf = folder / "main.pdf"
    page = "1" if chapter else "37"
    text = subprocess.check_output(["pdftotext", "-f", page, "-l", page, pdf, "-"],
                                   encoding="utf-8", timeout=30)
    if (MARKER in "".join(text.split())) != (stage != "cold"):
        raise ValueError(f"Wrong edit in {pdf}")
    log = (folder / "main.log").read_text(errors="replace")
    blg = (folder / "main.blg").read_text(errors="replace")
    if (re.search(r"(WARN|ERROR|FATAL) - ", blg) or "Missing character:" in log
            or (not chapter and re.search(r"Warning:|Overfull |Underfull |^! |^.*:\d+: ", log, re.M))):
        raise ValueError(f"Unexpected TeX or Biber diagnostics in {folder}")
    result = oracle.fingerprint(pdf, {
        "expect_pages": 2 if chapter else 49,
        "expect_files": {"main.toc": ["绪论", "参考文献"], "main.toe": ["Achievements"],
                         "main.bbl": ["barella_situ_2021", "Meyer2000"]},
    })
    result["links"] = oracle.links(pdf)
    if not chapter and not result["links"]:
        raise ValueError(f"No internal links in {pdf}")
    return result


def fingerprint(value):
    return bench.json_digest(value)


def report(work):
    env = read(work / "environment.json")
    orders = [list(ENGINES), *map(list, itertools.permutations(ENGINES))]
    if env["orders"] != orders or env["warmup_round"] != 0:
        raise ValueError("Wrong order or warmup")
    engines = env["engines"]
    if (len({engines[k]["engine_sha256"] for k in ENGINES}) != 3
            or len({engines[k]["plain_format_sha256"] for k in ENGINES}) != 1):
        raise ValueError("Need three different engines and one common format")
    reference = {}
    diagnostics = {}
    samples = {stage: [{} for _ in orders] for stage in STAGES}
    warm_wait = [{} for _ in orders]
    for index, order in enumerate(orders):
        for key in order:
            folder = work / f"{index}-{key}"
            row = read(folder / "sample.json")
            warm_wait[index][key] = row["warm_wait_s"]
            for stage in STAGES:
                rec = row[stage]
                scoped = stage == "chapter"
                fmt = "main" if stage in ("chapter", "preview") else "xelatex"
                if (rec["scope"] != (CHAPTER if scoped else "full")
                        or rec["fmt"] != fmt or rec["sync_page"] != (1 if scoped else 37)
                        or (not scoped and (rec["rerun"] or rec["bibliography_stale"]))):
                    raise ValueError(f"Wrong scope, format, SyncTeX or convergence: {folder}/{stage}")
                flags = {k: rec[k] for k in ("rerun", "bibliography_stale")}
                if flags != diagnostics.setdefault(stage, flags):
                    raise ValueError(f"Different rerun diagnostics: {folder}/{stage}")
                current = inspect(folder / stage, stage)
                if current != reference.setdefault(stage, current):
                    raise ValueError(f"Output differs from the control: {folder}/{stage}")
                samples[stage][index][key] = rec["seconds"]
        print(f"Verified round {index}", file=sys.stderr, flush=True)
    # The cached pass omits the unused oddpage helper declaration in main.aux.
    # Within a stage even the .aux must match. Across stages check the visible
    # document, links and all other sidecars, including both tables of contents.
    def without_aux(data):
        return {**data, "sidecars": {k: v for k, v in data["sidecars"].items() if k != "main.aux"}}

    if without_aux(reference["preview"]) != without_aux(reference["settle"]):
        raise ValueError("Cached preview differs from the edited full document")
    checks = {s: dict(pages=r["pages"], link_fragments=len(r["links"]), **diagnostics[s],
                      oracle_sha256=fingerprint(r), checked=len(orders) * len(ENGINES))
              for s, r in reference.items()}
    full_aux = (work / "0-plain/settle/main.aux").read_bytes()
    fast_aux = (work / "0-plain/preview/main.aux").read_bytes()
    declaration = b"\\providecommand \\oddpage@label [2]{}\n"
    if fast_aux not in (full_aux, full_aux.replace(declaration, b"", 1)):
        raise ValueError("Unexpected cached preview auxiliary change")
    checks["preview"]["omitted_oddpage_declaration"] = full_aux != fast_aux
    return dict(environment=env, checks=checks, samples_s=samples,
                preamble_wait=dict(samples_s=warm_wait, summary=score(warm_wait)),
                summary={s: score(rows) for s, rows in samples.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require_new_output(args.output, parser, "Choose a new output file")
    write(args.output, report(args.work))
