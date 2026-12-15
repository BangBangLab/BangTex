"""Seeded, independently deletable operations for the long-running profile."""

import json
import random
import shutil
import tempfile
from pathlib import Path

CASES = {"long-paragraphs": 32, "font-switches": 400, "many-inputs": 300, "many-pages": 200}
START = r"""\documentclass{article}
\font\plainfont="[DejaVuSans.ttf]/OT:+liga" at 10pt
\font\altfont="[DejaVuSans.ttf]/OT:-liga" at 14pt
\begin{document}
\setbox2=\hbox{\plainfont ffi}\setbox4=\hbox{\altfont ffi}
"""
END = "\\par Stress complete.\\end{document}\n"


def catalog(seed):
    return [{"id": key, "main": "main.tex", "suite": "stress", "description": f"{n} {key}",
             "passes": 1, "seed": seed, "operations": n, "expect_text": ["Stress complete."]}
            for key, n in CASES.items()]


def prepare(case, dest):
    rng = random.Random(case["seed"])
    ops = []
    for i in range(case["operations"]):
        token = rng.randrange(1000000)
        if case["id"] == "long-paragraphs":
            body = " ".join(rng.choice(("microstructure", r"con\-text", "efficiency", "WA", "ffi"))
                            for _ in range(800))
            body = body + r"\par\ifnum\prevgraf<2\errmessage{Short paragraph}\fi"
        elif case["id"] == "font-switches":
            order = rng.sample([("plainfont", 2), ("altfont", 4)], 2)
            body = "".join(fr"\setbox0=\hbox{{\{font} ffi}}\ifdim\wd0=\wd{ref}\else"
                           r"\errmessage{Font state leaked}\fi\copy0 " for font, ref in order)
        elif case["id"] == "many-inputs":
            name = f"piece-{token}-{i}.tex"
            (dest / name).write_text(fr"\def\piece{{{token}}}" + "\n")
            body = fr"\input{{{name}}}\ifnum\piece={token}\else\errmessage{{Wrong input}}\fi"
        else:
            body = fr"\label{{page-{i}}}\hbox{{\altfont Page {token}}}\newpage"
        ops.append(fr"\begingroup {token} {body}\endgroup" + "\n")
    rng.shuffle(ops)
    (dest / "main.tex").write_text(START + "".join(ops) + END)
    (dest / "sequence.json").write_text(json.dumps({"seed": case["seed"], "operations": ops}))


def minimize(operations, reproduces, budget=32):
    """Bounded delta debugging. Never accept a different failure as reproduction."""
    part = 2
    while len(operations) > 1 and budget > 0:
        size = (len(operations) + part - 1) // part
        for at in range(0, len(operations), size):
            trial = operations[:at] + operations[at + size:]
            if budget <= 0:
                return operations
            budget -= 1
            if trial and reproduces(trial):
                operations = trial
                part = max(2, part - 1)
                break
        else:
            if part >= len(operations):
                break
            part = min(2 * part, len(operations))
    return operations


def reduce_failure(source, target, test):
    def attempt(ops):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            shutil.copytree(source, work, dirs_exist_ok=True)
            (work / "main.tex").write_text(START + "".join(ops) + END)
            return test(work)
    original = json.loads((source / "sequence.json").read_text())["operations"]
    if attempt(original):
        reduced = minimize(original, attempt)
        (target / "reduced.tex").write_text(START + "".join(reduced) + END)
