"""Round-trip eval of the document importers.

Each synthetic technical-file document is rendered to Word (title, numbered Heading 1 sections,
a running header and a page-number footer, as in a controlled document), and from Word to PDF
with LibreOffice. Both are imported again and compared with the original sections: are the
same sections found, with the same headings, and is the text unchanged (it must be, because
evidence quotes are verified verbatim against it)?

This measures the importers on clean, machine-made files. Real documents (scans, multi-column
layouts, tables, tracked changes) are harder; this eval says nothing about those.
"""

from __future__ import annotations

import difflib
import re
import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel

from compliance_graph.parsing.text import normalize
from compliance_graph.product.documents import ProductDocument
from compliance_graph.product.importers import read_document

_NUMBER = re.compile(r"^\d+(?:\.\d+)*\.?\s+")


def render_docx(doc: ProductDocument, path: Path) -> Path:
    import docx
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = docx.Document()
    section = document.sections[0]
    section.header.paragraphs[0].text = f"{doc.product} · {doc.doc_key} v{doc.version} · controlled"
    footer = section.footer.paragraphs[0]
    footer.text = "Page "
    run = footer.add_run()
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            element = OxmlElement("w:fldChar")
            element.set(qn("w:fldCharType"), kind)
        else:
            element = OxmlElement("w:instrText")
            element.text = text
        run._r.append(element)
    document.add_heading(doc.title, level=0)
    for s in doc.sections:
        document.add_heading(f"{s.number}. {s.heading}", level=1)
        document.add_paragraph(s.text)
    document.save(str(path))
    return path


def docx_to_pdf(docx_path: Path, out_dir: Path) -> Path | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        return None
    subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
        check=True,
        capture_output=True,
        timeout=180,
    )
    pdf = out_dir / f"{docx_path.stem}.pdf"
    return pdf if pdf.exists() else None


class DocumentResult(BaseModel):
    document: str
    format: str
    expected: int
    found: int
    headings_matched: int
    texts_identical: int
    similarity: float  # mean SequenceMatcher ratio over expected sections (0 if missing)
    title_found: bool
    problems: list[str]


def compare(original: ProductDocument, path: Path, fmt: str) -> DocumentResult:
    imported = read_document(path)
    problems: list[str] = []
    headings = identical = 0
    ratios = []
    for i, s in enumerate(original.sections):
        if i >= len(imported.sections):
            problems.append(f"§{s.number} missing")
            ratios.append(0.0)
            continue
        got = imported.sections[i]
        if _NUMBER.sub("", got.heading) == s.heading:
            headings += 1
        else:
            problems.append(f"§{s.number} heading {got.heading!r}")
        text = normalize(got.text)
        ratio = difflib.SequenceMatcher(None, s.text, text, autojunk=False).ratio()
        ratios.append(ratio)
        if text == s.text:
            identical += 1
        else:
            problems.append(f"§{s.number} text differs (similarity {ratio:.3f})")
    for extra in imported.sections[len(original.sections) :]:
        problems.append(f"extra section {extra.heading!r}")
    return DocumentResult(
        document=original.id,
        format=fmt,
        expected=len(original.sections),
        found=len(imported.sections),
        headings_matched=headings,
        texts_identical=identical,
        similarity=round(sum(ratios) / len(ratios), 4) if ratios else 0.0,
        title_found=imported.title == original.title,
        problems=problems,
    )


def run(docs: list[ProductDocument], work_dir: Path) -> list[DocumentResult]:
    work_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for doc in docs:
        docx_path = render_docx(doc, work_dir / f"{doc.doc_key}_v{doc.version}.docx")
        results.append(compare(doc, docx_path, "docx"))
        pdf = docx_to_pdf(docx_path, work_dir)
        if pdf is not None:
            results.append(compare(doc, pdf, "pdf"))
    return results


def render(results: list[DocumentResult], git_rev: str) -> str:
    lines = [
        "# Document import round-trip eval",
        "",
        "> Research prototype, not legal or regulatory advice. The synthetic technical file is "
        "rendered to Word (with a running header and a page-number footer) and to PDF "
        "(LibreOffice), then imported again. Clean, machine-made files: an easier case than "
        "real documents (scans, multi-column layouts, tables).",
        "",
        f"- Code: `{git_rev}`",
        "",
        "## Summary",
        "",
        "| Format | Documents | Sections found / expected | Headings matched | "
        "Texts identical | Mean similarity | Titles found |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for fmt in ("docx", "pdf"):
        rs = [r for r in results if r.format == fmt]
        if not rs:
            lines.append(f"| {fmt} | not run (LibreOffice not found) | | | | | |")
            continue
        expected = sum(r.expected for r in rs)
        lines.append(
            f"| {fmt} | {len(rs)} | {sum(min(r.found, r.expected) for r in rs)}/{expected} | "
            f"{sum(r.headings_matched for r in rs)}/{expected} | "
            f"{sum(r.texts_identical for r in rs)}/{expected} | "
            f"{sum(r.similarity * r.expected for r in rs) / expected:.4f} | "
            f"{sum(r.title_found for r in rs)}/{len(rs)} |"
        )
    lines += [
        "",
        "*Texts identical*: the imported section text equals the original after whitespace "
        "normalisation, so evidence quotes verified against one also match the other.",
        "",
        "## Per document",
        "",
        "| Document | Format | Sections | Headings | Identical | Similarity | Problems |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for r in results:
        problems = "; ".join(r.problems[:4]) + (" …" if len(r.problems) > 4 else "")
        lines.append(
            f"| {r.document} | {r.format} | {r.found}/{r.expected} | {r.headings_matched} | "
            f"{r.texts_identical} | {r.similarity:.4f} | {problems or '–'} |"
        )
    return "\n".join(lines) + "\n"
