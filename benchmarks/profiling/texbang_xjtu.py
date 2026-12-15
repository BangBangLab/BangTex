"""Run the XJTU master's example with three BangTex builds through TexBang.

Use TexBang's Python environment. Each run installs private copies via the real
launcher, checks the strict sandbox, and works on exports from a local Git tree.
"""

import argparse
import asyncio
import io
import itertools
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

from common import bench, require_new_output, reset_bangtex_env, write_json_atomic


ENGINES = ("plain", "previous", "candidate")
CHAPTER = "Main_Spine/c4"
MARKER = "预览验证通过。"
STAGES = ("cold", "chapter", "settle", "preview")


def digest(path):
    return bench.digest(path)


def write(path, obj):
    require_new_output(path)
    write_json_atomic(path, obj)


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args])


def export_thesis(args):
    revision = git(args.thesis, "rev-parse", "--verify", f"{args.rev}^{{commit}}").decode().strip()
    source = args.work / "source"
    archive = git(args.thesis, "archive", "--format=zip", revision)
    with zipfile.ZipFile(io.BytesIO(archive)) as repo:
        for name in repo.namelist():
            if not any(part.startswith(".") for part in Path(name).parts):
                repo.extract(name, source)
    hashes = {p.relative_to(source).as_posix(): digest(p)
              for p in sorted(source.rglob("*")) if p.is_file()}
    if not {"main.tex", "XJTU-thesis.cls", CHAPTER + ".tex"} <= hashes.keys():
        raise ValueError("Expected the XJTU master's example")
    return dict(revision=revision, files=len(hashes),
                sha256=bench.json_digest(hashes))


def install(args, key, sandbox):
    prefix = args.work / key
    stage = prefix / "stage" / "build"
    (stage / "formats").mkdir(parents=True)
    (stage / "bangtex").symlink_to(getattr(args, key))
    (stage / "formats/xelatex.fmt").symlink_to(args.fmt)
    subprocess.run(["sh", args.texbang / "scripts/install-bangtex.sh", stage.parent, prefix],
                   check=True, stdout=subprocess.DEVNULL)
    lib = prefix / "lib/bangtex"
    # The normal /usr/local installation is already in the sandbox. Mount only
    # this test installation's launcher and libraries read-only as well.
    sandbox._EXTRA_TEX_RO += (str(prefix / "bin"), str(prefix / "lib"))
    path = str(prefix / "bin") + os.pathsep + os.environ["PATH"]
    command, env = sandbox.wrap_command(
        ["sh", "-ec", 'command -v bangtex; sha256sum "$1" "$2"', "sh",
         str(lib / "bangtex"), str(lib / "formats-plain/xelatex.fmt")],
        rw_paths=[], workdir=args.work / "source", readonly_workdir=True,
        env={"PATH": path})
    lines = subprocess.check_output(command, env=env, text=True).splitlines()
    engine_hash = digest(getattr(args, key))
    if (lines[0] != str(prefix / "bin/bangtex") or lines[1].split()[0] != engine_hash
            or digest(lib / "formats/xelatex.fmt") != digest(args.fmt)):
        raise ValueError(f"Unexpected engine or format for {key}")
    return dict(engine_sha256=engine_hash, plain_format_sha256=lines[2].split()[0])


def capture(paths, result, stage, dest, synctex):
    scoped = stage == "chapter"
    fast = stage in ("chapter", "preview")
    log = result.log
    if (result.outcome.value != "ok" or result.exit_code != 0 or result.pdf_kept
            or result.engine != "bangtex" or result.recovered or result.shell_escape != "off"
            or result.scope != (CHAPTER if scoped else "full")
            or result.engine_pass != ("fast" if fast else "full")
            or log is None or log.errors or log.undefined_references or log.undefined_citations
            or (not scoped and (log.warnings or log.bibliography_stale or log.rerun_needed))):
        raise ValueError(f"Invalid {stage} result: {result.as_dict()}")
    raw = paths.log.read_text(errors="replace")
    fmt = "main" if fast else "xelatex"
    if f"preloaded format={fmt} " not in raw.splitlines()[0] or "Missing character:" in raw:
        raise ValueError(f"Unexpected format or missing glyph in {stage}")
    chapter = paths.root / (CHAPTER + ".tex")
    points = synctex.source_to_pdf(paths.pdf, chapter, 5, paths.root)
    if not points or points[0].page != (1 if scoped else 37):
        raise ValueError(f"Bad forward SyncTeX result for {stage}")
    point = points[0]
    back = synctex.pdf_to_source(paths.pdf, point.page, point.x, point.y, paths.root)
    if not back or back.file != chapter or back.line != 5:
        raise ValueError(f"Bad inverse SyncTeX result for {stage}")
    dest.mkdir()
    for suffix in ("pdf", "log", "blg", "bbl", "toc", "toe", "aux", "synctex.gz"):
        shutil.copyfile(paths.build_dir / f"main.{suffix}", dest / f"main.{suffix}")
    for suffix in ("out", "lof", "lot"):
        optional = paths.build_dir / f"main.{suffix}"
        if optional.is_file():
            shutil.copyfile(optional, dest / f"main.{suffix}")
    return dict(seconds=result.duration, scope=result.scope, fmt=fmt, sync_page=point.page,
                rerun=log.rerun_needed, bibliography_stale=log.bibliography_stale)


async def trial(args, key, dest):
    from nexttex import synctex
    from nexttex.compile import CompileScheduler, ProjectPaths

    dest.mkdir()
    with tempfile.TemporaryDirectory(dir=args.work) as tmp:
        root = Path(tmp) / "project"
        shutil.copytree(args.work / "source", root)
        paths = ProjectPaths(root, root / "main.tex", Path(tmp) / "build")
        job = CompileScheduler(paths, engine_setting=lambda: "bangtex")
        row = {}
        try:
            cold = await job.build(force_full=True, clean=True)
            start = time.perf_counter()
            if not await job.wait_preamble_warm():
                raise ValueError(f"Failed to warm preamble for {key}: {cold.as_dict()}")
            row["warm_wait_s"] = time.perf_counter() - start
            expected = args.work / key / "lib/bangtex/formats-plain/xelatex.fmt"
            if f"INPUT {expected}" not in paths.pdf.with_suffix(".fls").read_text().splitlines():
                raise ValueError("latexmk did not load the selected format")
            row["cold"] = capture(paths, cold, "cold", dest / "cold", synctex)
            chapter = root / (CHAPTER + ".tex")
            original = chapter.read_text(encoding="utf-8")
            before = "引用位置出现问号时"
            if original.count(before) != 1 or before not in original.splitlines()[4]:
                raise ValueError("XJTU chapter edit anchor changed")
            edited = original.replace(before, MARKER + before)
            chapter.write_text(edited, encoding="utf-8")
            job.note_edit(chapter, edited, original)
            # The first edit uses the cost of the cold build. A whole-document
            # preview first would make scoping depend on the 2 s fast-pass cutoff.
            steps = (("chapter", dict(focus=chapter, typing=True)),
                     ("settle", dict(force_full=True)), ("preview", {}))
            for stage, kwargs in steps:
                result = await job.build(**kwargs)
                if stage == "settle":
                    await job.wait_preamble_warm()
                row[stage] = capture(paths, result, stage, dest / stage, synctex)
        finally:
            job.cleanup()
    write(dest / "sample.json", row)
    return row


async def run(args):
    args.work.mkdir(parents=True)
    os.environ.pop("NEXTTEX_LIVE", None)
    for var in ("TEXFORMATS", "TEXMFCNF"):
        os.environ.pop(var, None)
    reset_bangtex_env({
        "TEXBANG_SANDBOX_MODE": "strict",
        "XETEX_CACHE_FAILED_TFM": "1",
        "BANGTEX_PROBE_INSTALLED_TFM_ONLY": "1",
        "SOURCE_DATE_EPOCH": "1797206400",
        "FORCE_SOURCE_DATE": "1",
        "TZ": "UTC",
        "XDG_DATA_HOME": str(args.work / "data"),
        "XDG_CONFIG_HOME": str(args.work / "config"),
    })
    sys.path.insert(0, str(args.texbang))
    from nexttex import sandbox
    status = sandbox.probe_sandbox()
    if not status.active or status.mode != "strict":
        raise ValueError("Strict TexBang sandbox required")
    thesis = export_thesis(args)
    engines = {key: install(args, key, sandbox) for key in ENGINES}
    if len({e["plain_format_sha256"] for e in engines.values()}) != 1:
        raise ValueError("The private format differs between engines")
    orders = [ENGINES, *itertools.permutations(ENGINES)]
    write(args.work / "environment.json", dict(
        texbang=git(args.texbang, "rev-parse", "HEAD").decode().strip(), thesis=thesis,
        engines=engines, format_sha256=digest(args.fmt), sandbox=status.version,
        cpus=sorted(os.sched_getaffinity(0)), warmup_round=0, orders=orders))
    path = os.environ["PATH"]
    for index, order in enumerate(orders):
        for key in order:
            os.environ["PATH"] = str(args.work / key / "bin") + os.pathsep + path
            row = await trial(args, key, args.work / f"{index}-{key}")
            print(index, key, *(f"{stage}={row[stage]['seconds']:.3f}" for stage in STAGES),
                  flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("texbang", "thesis", "fmt", "work"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    for name in ENGINES:
        parser.add_argument("--" + name, type=lambda p: Path(bench.executable(p)), required=True)
    parser.add_argument("--rev", default="765ee0c7750766ea2886f329f3ef5b546eb27731")
    asyncio.run(run(parser.parse_args()))
