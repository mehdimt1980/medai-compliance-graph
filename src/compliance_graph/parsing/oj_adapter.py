"""Rewrite Official Journal (OJ) XHTML into the consolidated-text structure, in place.

The OJ and consolidated formats share element ids (``art_N``, ``anx_X``) and two-cell label
tables for points, but differ in class names and in how numbered paragraphs are marked up
(OJ: ``div id="010.002"`` whose first paragraph starts with "2. "). Rewriting the tree lets
the same parser, with the same numbering validation, read both formats.
"""

from __future__ import annotations

import re

from lxml import etree

_CLASS_MAP = {
    "oj-ti-art": "title-article-norm",
    "oj-sti-art": "stitle-article-norm",
    "oj-normal": "norm",
    "oj-note": "footnote",
    "oj-ti-grseq-1": "title-gr-seq-level-1",
    "oj-ti-grseq-2": "title-gr-seq-level-2",
    "oj-ti-grseq-3": "title-gr-seq-level-3",
}
_PARAGRAPH_ID = re.compile(r"^\d{3}\.\d{3}$")
_LEADING_NUMBER = re.compile(r"^\s*(\d+[a-z]*)\.\s+", re.UNICODE)


def _local(el: etree._Element) -> str:
    return etree.QName(el).localname


def is_oj(root: etree._Element) -> bool:
    return any("oj-ti-art" in (el.get("class") or "") for el in root.iter() if el.get("class"))


def _rename_classes(root: etree._Element) -> None:
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        # OJ footnote references in the text (<a href="#ntr1-...">, usually without a class)
        # get the "#E..." form the parser already treats as a footnote reference.
        if _local(el) == "a" and (el.get("href") or "").startswith("#ntr"):
            el.set("href", "#E" + el.get("href")[1:])
        if el.get("class"):
            el.set("class", " ".join(_CLASS_MAP.get(c, c) for c in el.get("class").split()))


def _annex_titles(root: etree._Element) -> None:
    """In an annex, the first oj-doc-ti is "ANNEX X", the second its subtitle."""
    for annex in list(root.iter()):
        if not isinstance(annex.tag, str) or not (annex.get("id") or "").startswith("anx_"):
            continue
        titles = [d for d in annex.iter() if "oj-doc-ti" in (d.get("class") or "")]
        for i, title in enumerate(titles[:2]):
            title.set("class", "title-annex-1" if i == 0 else "title-annex-2")


def _enclosing_article(el: etree._Element) -> str | None:
    node = el.getparent()
    while node is not None:
        if (node.get("id") or "").startswith("art_"):
            return node.get("id")
        node = node.getparent()
    return None


def _paragraph_divs(root: etree._Element) -> list[str]:
    """``div id="NNN.MMM"`` -> ``div.norm`` with a ``span.no-parag`` label (consolidated)."""
    issues = []
    for div in list(root.iter()):
        if not isinstance(div.tag, str) or not _PARAGRAPH_ID.match(div.get("id") or ""):
            continue
        if _enclosing_article(div) != f"art_{int(div.get('id')[:3])}":
            # Articles that amend other acts quote those acts' paragraphs, re-using ids such
            # as "011.003" inside Art. 109. That quoted text is not a paragraph of this act.
            continue
        first = next((c for c in div if isinstance(c.tag, str)), None)
        text = (first.text or "") if first is not None else ""
        m = _LEADING_NUMBER.match(text)
        if first is None or m is None:
            issues.append(f"paragraph {div.get('id')}: no leading number")
            continue
        first.text = text[m.end() :]
        label = etree.Element(etree.QName(div, "span"))
        label.set("class", "no-parag")
        label.text = f"{m.group(1)}. "
        div.insert(0, label)
        div.set("class", "norm")
    return issues


def _annex_list_rows(root: etree._Element) -> None:
    """OJ annex lists are three-cell tables (empty, "11.", text); the consolidated text prints
    the same items as hanging-indent paragraphs ("11. text"). Rewrite them to that shape so
    both versions get the same provision ids (``anx_I.pt_11``) and citations."""
    # Collect first: replacing elements while iterating makes lxml skip the following ones.
    for table in list(root.iter()):
        if not isinstance(table.tag, str) or _local(table) != "table":
            continue
        rows = [r for r in table.iter() if isinstance(r.tag, str) and _local(r) == "tr"]
        if len(rows) != 1:
            continue
        cells = [c for c in rows[0] if isinstance(c.tag, str) and _local(c) == "td"]
        if len(cells) != 3 or "".join(cells[0].itertext()).strip():
            continue
        label = " ".join("".join(cells[1].itertext()).split())
        if not re.fullmatch(r"\d+\.", label):
            continue
        text = " ".join("".join(cells[2].itertext()).split())
        div = etree.Element(etree.QName(table, "div"))
        div.set("style", "margin-left: 30pt; text-indent: -30pt")
        para = etree.SubElement(div, etree.QName(table, "p"))
        para.set("class", "norm")
        para.text = f"{label} {text}"
        div.tail = table.tail
        table.getparent().replace(table, div)


def adapt_oj(root: etree._Element) -> list[str]:
    """Rewrite ``root`` in place; returns issues (paragraphs that could not be converted)."""
    _rename_classes(root)
    _annex_titles(root)
    _annex_list_rows(root)
    return _paragraph_divs(root)
