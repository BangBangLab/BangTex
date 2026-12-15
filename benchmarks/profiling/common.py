"""Shared helpers for BangTex profiling, replay, and reporting scripts."""

from contextlib import contextmanager
import importlib.util
import json
import math
import os
from pathlib import Path
import statistics
import sys
import tempfile
from zipfile import ZipFile

PROFILING_DIR = Path(__file__).resolve().parent
BENCH_DIR = PROFILING_DIR.parent
REPO_ROOT = BENCH_DIR.parent
TOOLS_DIR = REPO_ROOT / "tools"

for _path in (str(BENCH_DIR), str(TOOLS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import bench
import execution
import oracle
import workflow
from bangtex_format_cache import materialize
from bangtex_preamble import GUARD

TOOL = TOOLS_DIR / "bangtex-multipass"
TOOL_FILES = ("bangtex-multipass", "bangtex_format_cache.py", "bangtex_preamble.py")
BASELINE_FIELDS = ("format_sha256", "font_inventory_sha256", "fixed_env", "font_probe_options")


def oracle_digest(observed):
    return bench.json_digest(observed)


def strip_oracle(oracle_dict):
    return {k: v for k, v in oracle_dict.items() if k not in ("rounds", "edits")}


def tool_digests(tool_path):
    base = Path(tool_path)
    return {name: bench.digest(base.with_name(name)) for name in TOOL_FILES}


def load_tool_module(tool_path, module_name="bangtex_preamble", filename="bangtex_preamble.py"):
    spec = importlib.util.spec_from_file_location(module_name, Path(tool_path).with_name(filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_json(path):
    return json.loads(Path(path).read_bytes())


def require_new_output(path, parser=None, message="use a new output path"):
    path = Path(path)
    if path.exists():
        if parser is not None:
            parser.error(message)
        raise ValueError(message)
    return path


def write_json_atomic(path, payload, *, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    kwargs = dict(separators=(",", ":")) if compact else dict(indent=2)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, **kwargs)
            stream.write("\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def validate_positive_finite(values, message="need positive, finite timings"):
    for value in values:
        if not math.isfinite(value) or value <= 0:
            raise ValueError(message)


def comparison(samples, key, *, baseline_key="before"):
    left = [v["total_s"] for v in samples[baseline_key]]
    right = [v["total_s"] for v in samples[key]]
    if not left or len(left) != len(right):
        raise ValueError("unpaired measurements")
    a, b = statistics.median(left), statistics.median(right)
    return dict(pairs=len(left), wins=sum(y < x for x, y in zip(left, right)),
                delta_ms=1000 * (b - a), gain_pct=100 * (1 - b / a))


def metrics(samples):
    times = [s["total_s"] for s in samples]
    result = dict(median_s=statistics.median(times), stdev_s=statistics.stdev(times))
    if "cpu_s" in samples[0]:
        result["median_cpu_s"] = statistics.median(s["cpu_s"] for s in samples)
    if "peak_kib" in samples[0]:
        result["max_peak_kib"] = max(s["peak_kib"] for s in samples)
    return result


def is_regression(diff):
    # A ratio such as 1.02 can round across a strict percentage boundary.
    return round(diff["gain_pct"], 9) < -2 and round(diff["delta_ms"], 9) > 15


def is_improvement(diff):
    return round(diff["gain_pct"], 9) >= 2 and diff["wins"] >= 5


def break_even(first_delta, saving):
    if first_delta <= 0:
        return 0
    return math.ceil(first_delta / saving) if saving > 0 else None


def cost_gate_passes(net, ref_s, stdev_s):
    return net >= 0.1 * ref_s and net > max(0.1, 2 * stdev_s)


def validate_baseline(base, env, *, fields=BASELINE_FIELDS, check_tools=False,
                      skip_engine_tool=True):
    if base["errors"] or base["mode"] != "pdf":
        raise ValueError("a successful PDF baseline is required")
    for field in fields:
        if base["environment"][field] != env[field]:
            raise ValueError(f"baseline mismatch: {field}")
    if check_tools:
        for tool, version in env["tools"].items():
            if skip_engine_tool and tool == "engine":
                continue
            if base["environment"]["tools"].get(tool) != version:
                raise ValueError(f"tool differs from reference: {tool}")


@contextmanager
def open_traces(source):
    source = Path(source)
    if source.is_dir():
        def read(name, subdir=None):
            if Path(name).name != name:
                raise ValueError("invalid trace name")
            target = source / subdir / name if subdir else source / name
            return target.read_bytes()
        yield read
    else:
        with ZipFile(source) as archive:
            def read(name, subdir=None):
                if Path(name).name != name:
                    raise ValueError("invalid trace name")
                rel = f"{subdir}/{name}" if subdir else name
                return archive.read(rel)
            yield read


def reset_bangtex_env(overrides=None, *, fixed=False):
    for key in execution.BANGTEX_ENV_VARS:
        os.environ.pop(key, None)
    if fixed:
        os.environ.update(execution.FIXED_ENV)
    if overrides:
        for key, value in overrides.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)


def paired_trials(labels, run_fn, *, warmups=1, pairs=6, alternating=True, on_round=None):
    labels = list(labels)
    samples = {label: [] for label in labels}
    for i in range(-warmups, pairs):
        if alternating:
            order = labels if i % 2 == 0 else list(reversed(labels))
        else:
            offset = i % len(labels)
            order = labels[offset:] + labels[:offset]
        for label in order:
            result = run_fn(label, i)
            if i >= 0:
                samples[label].append(result)
        if on_round is not None:
            on_round(i)
    return samples


def parse_fls(fls_path, job_root, *, exclude=(), strict=False):
    """Parse a XeTeX -recorder .fls file into (job_outputs, external_inputs)."""
    root = Path(job_root).resolve()
    excluded = {Path(p).resolve() for p in exclude}
    devnull = Path(os.devnull).resolve()
    outputs, external = set(), set()
    for row in Path(fls_path).read_text().splitlines():
        kind, _, name = row.partition(" ")
        if kind == "PWD":
            continue
        if kind == "OUTPUT":
            path = (root / name).resolve()
            outputs.add(str(path.relative_to(root)))
        elif kind == "INPUT":
            path = (root / name).resolve()
            if path.is_relative_to(root) or path == devnull or path in excluded:
                continue
            if not path.is_file():
                if strict:
                    raise ValueError("unknown external input")
                continue
            external.add(path)
        elif strict:
            raise ValueError("unexpected recorder entry")
    return outputs, external


def charge_fmt_cache(fmt, cache_dir, cwd, timeout):
    """Run fmt_cache.py as a fresh subprocess and return (plain_path, Step)."""
    step = bench.execute([sys.executable, "-B", str(PROFILING_DIR / "fmt_cache.py"),
                          str(fmt), "--cache-dir", str(cache_dir)], cwd, timeout)
    return Path(step.output.strip()), step


def split_preamble(doc_path, header_lines, *, profile=None, preserve_lines=False,
                   expect_next=None, expect_last=None):
    """Split the first header_lines of doc_path into pre.tex + pre.json."""
    doc = Path(doc_path)
    job = doc.parent
    lines = doc.read_text().splitlines(keepends=True)
    if expect_next is not None and not lines[header_lines].startswith(expect_next):
        raise ValueError("fixture boundary changed")
    if expect_last is not None and not lines[header_lines - 1].startswith(expect_last):
        raise ValueError("class landmark changed")
    (job / "pre.tex").write_text(GUARD + "\n" + "".join(lines[:header_lines]))
    config = {"static": True, "preamble": "pre.tex"}
    if profile is not None:
        config["profile"] = profile
    (job / "pre.json").write_text(json.dumps(config) + "\n")
    padding = "%\n" * (header_lines - 1) if preserve_lines else ""
    doc.write_text("\\input{pre.tex}\n" + padding + "".join(lines[header_lines:]))


def multipass_cmd(case, job, *, tool, engine, fmt, format_cache=None,
                  preamble_cache=None, preamble_config=None, pdf_every_pass=False,
                  python_prefix=False):
    cmd = [sys.executable, str(tool)] if python_prefix else [str(tool)]
    cmd.extend(["--engine", str(engine), "--format", str(fmt),
                "--passes", str(case["passes"])])
    if pdf_every_pass:
        cmd.append("--pdf-every-pass")
    if format_cache is not None:
        cmd.extend(["--format-cache", str(format_cache)])
    for task in workflow.tools(case):
        if task["name"] != "bibtex":
            raise ValueError("the CLI only supports BibTeX")
        spec = str(task["after"]) + (":" + task["stem"] if "stem" in task else "")
        cmd.extend(["--bibtex-after", spec])
    if preamble_cache is not None:
        cmd.extend(["--preamble-cache", str(preamble_cache)])
    if preamble_config is not None:
        cmd.extend(["--preamble-config", str(preamble_config)])
    return [*cmd, str(Path(job) / case["main"])]


def check_recheck_regressions(primary, rechecks, affinities, *, nested_modes=False):
    """Validate independent-core rechecks and return surviving regression paths."""
    for key in rechecks:
        if affinities[key, True] & affinities[key, False]:
            raise ValueError("repeat on independent cores")
        if nested_modes and set(rechecks[key]) != set(primary[key]):
            raise ValueError("repeat every mode on independent cores")
    regressions = []
    if nested_modes:
        for key, modes in primary.items():
            for mode, stages in modes.items():
                for stage, row in stages.items():
                    if row["recheck"] and (key not in rechecks or rechecks[key][mode][stage]["recheck"]):
                        regressions.append([key, mode, stage])
    else:
        for key, stages in primary.items():
            for stage, row in stages.items():
                if row["recheck"] and (key not in rechecks or rechecks[key][stage]["recheck"]):
                    regressions.append([key, stage])
    return regressions
