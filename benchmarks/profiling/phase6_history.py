"""Small reviewed edits of hash-locked fixtures. Apply only to private copies."""

from itertools import zip_longest


CASES = ["thu-dissertation", "indexed-handbook", "bilingual-thesis", "edit-chapters",
         "section-bibliographies"]


def changes(case):
    """Each step applies to the preceding state, including the page insertion."""
    key, main = case["id"], case["main"]
    page = "\n\\clearpage Inserted page.\\clearpage\n"
    if key == "thu-dissertation":
        first = "data/chap01.tex"
        return [
            ("first", first, "论文的语言及表述", "论文语言和表述"),
            ("last", "data/chap04.tex", "模板支持 BibTeX", "此模板支持 BibTeX"),
            ("page", first, r"\section{论文语言和表述}", page + r"\section{论文语言和表述}"),
            ("xref", first, "研究生学位论文撰写", r"参见公式~\eqref{eq:example}。研究生学位论文撰写"),
            ("dependency", "thusetup.tex", None,
             "\n\\AtBeginDocument{\\renewcommand{\\contentsname}{Revised contents}}\n")]
    if key == "indexed-handbook":
        return [
            ("first", main, "A note at the start.", "A revised note at the start."),
            ("last", main, "Final record.", "Final record. Reviewed."),
            ("page", main, r"\chapter{Measurements}", page + r"\chapter{Measurements}"),
            ("dependency", "rows.tex", r"\rowentry{20}", r"\rowentry{2200}")]
    if key == "bilingual-thesis":
        return [
            ("first", "first.tex", "正文第一章", "修订第一章"),
            ("last", "second.tex", "研究背景", "相关背景"),
            ("page", "first.tex", None, page),
            ("xref", "first.tex", r"\hyperref[method]", r"\hyperref[back]")]
    if key == "edit-chapters":
        return [
            ("first", "first.tex", "{First}", "{Changed}"),
            ("last", "last.tex", "{Last}", "{Revised}"),
            ("page", "first.tex", None, page),
            ("xref", "first.tex", r"\pageref{last}", r"\pageref{first}"),
            ("dependency", "theme.tex", "{Original}", "{Updated}")]
    if key == "section-bibliographies":
        return [
            ("first", main, "Title of first chapter", "Revised first chapter"),
            ("last", main, "Title of third chapter}", "Title of third chapter} Revised."),
            ("page", main, r"\chapter{Title of second", page + r"\chapter{Title of second"),
            ("dependency", "biblatex-examples.bib", "{Advanced inorganic chemistry}",
             "{Revised inorganic chemistry}")]
    raise ValueError(key)


def history(case, source):
    main = case["main"]
    edits = changes(case)
    files = {name: (source / name).read_text() for name in {main, *(e[1] for e in edits)}}
    original = files.copy()
    yield "initial", case, {}, None
    yield "unchanged", case, {}, ("line", marker(files[main], r"\end{document}"))
    current = case.copy()
    for name, path, old, new in edits:
        prior = files[path]
        if old is not None and prior.count(old) != 1:
            raise ValueError(f"{path}: expected exactly one edit anchor {old!r}")
        text = prior + new if old is None else prior.replace(old, new)
        files[path] = text
        if path == main:
            index = next(i for i, (a, b) in enumerate(zip_longest(prior.splitlines(), text.splitlines()), 1)
                         if a != b)
            target = ("line", index)
        else:
            target = ("input", path) if path.endswith(".tex") else None
        if name == "page":
            if case["id"] == "edit-chapters":
                current["expect_pages"] = 3
            if case["id"] == "bilingual-thesis":
                current["links"] = [[7, "MethodLink", 9], [9, "BackgroundLink", 7]]
                current["expect_files"] = {**case["expect_files"],
                    "main.aux": [r"\newlabel{back}{{一}{1}", r"\newlabel{method}{{二}{3}"]}
        if case["id"] == "bilingual-thesis" and name == "xref":
            current["links"] = [[7, "MethodLink", 7], [9, "BackgroundLink", 7]]
        yield name, current.copy(), {path: text}, target
    yield "undo", case, original, None


def marker(text, token):
    hits = [i for i, line in enumerate(text.splitlines(), 1) if line.strip().startswith(token)]
    if len(hits) != 1:
        raise ValueError(f"expected one {token} landmark")
    return hits[0]
