"""Compare macro argument handling and error recovery using a fixed seed."""

import argparse
from pathlib import Path
import random
import subprocess
import tempfile

from common import REPO_ROOT, execution


PREFIX = r"""\catcode123=1 \catcode125=2 \catcode35=6
\tracingstats=1
\def\all#1#2#3#4#5#6#7#8#9{\trio{#1}{#2}{#3}\trio{#9}{#6}{#8}}
\def\trio#1#2#3{[#1/#2/#3]}
\def\delim#1abab#2!{<#2:#1>}
\def\fwd#1{\delim #1abab{#1}!}
\def\grab#1#2{[#1:#2]}
\def\short#1{\grab{#1}}
"""

ERRORS = {
    "par": r"\trio{one}{two}{abc\par} \message{AFTER} \end",
    "extra": r"\trio{one}{two}} \message{AFTER} \end",
    "eof": r"\trio{one}{two}{abc",
    "input-stack": r"\def\inf#1{\inf{#1}X} \inf{bad} \end",
    "param-stack": r"\def\inf#1#2#3#4#5#6#7#8#9{\inf abcdefghiX} \inf abcdefghi \end",
    "outer-list": r"\def\send{\trio{A}{\stop}{X}} \outer\def\stop{X} \send \message{AFTER} \end",
    "par-list": r"\long\def\send{\trio{one}{two}{abc\par}} \send \message{AFTER} \end",
    "prefix": r"\def\req x#1abab#2!{<#1:#2>} \req y\end",
    "outer-file": r"\outer\def\stop{X} \trio{A}{\stop}{X} \message{AFTER} \end",
}


def generated():
    rng = random.Random(20261219)
    atoms = ["A", "B", "X", r"\relax ", "xy", "七", "🍎", "Z"]

    def group(depth=0):
        values = []
        for _ in range(rng.randrange(5)):
            values.append(group(depth + 1) if depth < 4 and rng.random() < .24
                          else rng.choice(atoms))
        return "{" + "".join(values) + "}"

    output = [PREFIX]
    for _ in range(2500):
        output.append(r"\edef\xx{\all" + "".join(group() for _ in range(9)) +
                      r"\fwd" + group() + r"\delim " +
                      rng.choice(["aba", "abx", "aabx", "aax", ""]) + group() +
                      "abab" + group() + r"!\short" + group() + group() + "}\n" +
                      r"\message{\meaning\xx}" + "\n")
    return "".join(output) + r"\end"


def generated_definitions():
    # Keep more live definitions than cache slots. An alias delays the last
    # release while the same name receives a list of a different length.
    rng = random.Random(126203)
    commands = [r"\expandafter\edef", r"\protected\expandafter\edef",
                r"\long\expandafter\edef", r"\expandafter\xdef",
                r"\protected\long\expandafter\xdef"]
    parts = [r"\the\toks0 ", r"\the\toks1 ", r"\the\font ", r"\the\count0 ",
             r"\unexpanded{A{😀}\relax\par 甲}", r"\detokenize{abc\foo 𐀀}",
             r"\unexpanded{}", r"\detokenize{}", r"\macro{B}", r"\the\dimen0 ",
             r"\number\count0 ", r"\romannumeral\count0 ", "{abc}七", r"\relax ",
             r"\string\y ", r"\the\skip0 ", r"\unexpanded{#1}"]
    output = [PREFIX, r"\count0=23 \toks0={test \relax \par {a}😀} \toks1={}",
              r"\def\macro#1{C#1D}"]
    for i in range(10000):
        name = r"\csname m" + str(rng.randint(1, 1470)) + r"\endcsname"
        command = rng.choice(commands)
        body = "".join(rng.choices(parts, k=rng.randint(2, 22))) + "X" * rng.randint(0, 65)
        output.append(r"\expandafter\let\expandafter\old" + name)
        output.append(command + name + "#1{" + body + "}")
        if i % 13 == 0:
            output.append(r"\message{A\meaning\old}\let\old=\relax")
        if i % 211 == 0:
            output.append(r"\advance\count0 by 1")
    return "\n".join(output) + "\n" + r"\end"


def run(engine, source, name):
    env = execution.clean_env({"TEXMFCNF": REPO_ROOT / "source/texk/kpathsea",
                               "TEXINPUTS": ".", "TEXFORMATS": "."}, fixed=True)
    with tempfile.TemporaryDirectory() as td:
        job = Path(td)
        (job / "test.tex").write_text(source, encoding="utf-8")
        result = subprocess.run([str(engine), "-ini", "-etex", "-interaction=nonstopmode",
                                 "-no-pdf", "-no-shell-escape", "test"], cwd=job, env=env,
                                capture_output=True, timeout=30)
        if result.returncode != int(name in ERRORS) or result.stderr:
            raise ValueError(f"{name} {engine}: {result.returncode}, "
                             f"{result.stdout[-500:]!r} {result.stderr[:1500]!r}")
        xdv = job / "test.xdv"
        return result.stdout, (job / "test.log").read_bytes(), xdv.read_bytes() if xdv.exists() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("variants", type=Path, nargs="+")
    args = parser.parse_args()
    tests = REPO_ROOT / "source/texk/web2c/xetexdir/tests"
    cases = {stem: (tests / f"{stem}.tex").read_text(encoding="utf-8")
             for stem in ("macro-args", "macro-scan", "macro-defs")}
    cases["random"] = generated()
    cases["random-definitions"] = generated_definitions()
    cases.update({k: PREFIX + v for k, v in ERRORS.items()})
    for name, source in cases.items():
        reference = run(args.before.resolve(strict=True), source, name)
        for engine in args.variants:
            if run(engine.resolve(strict=True), source, name) != reference:
                raise ValueError(f"{name} {engine}: terminal, transcript or XDV mismatch")
        print(name, "MATCH")


if __name__ == "__main__":
    main()
