"""Import real technical-file documents (Word, PDF, Markdown, plain text) into the project's
document format (see documents.py), so they go through the same loader, embedding, evidence
judging and review as the synthetic file.

The importer only restructures text: headings start sections, and paragraphs and table rows are
kept in reading order. It never rewrites wording, because evidence quotes are verified verbatim
against the stored section text. Each section records where it came from (pages or paragraphs),
and each document records the source file's SHA-256.

Limits: no OCR (scanned PDFs have no text layer), PDF headings are detected from font size and
weight, multi-column PDF layouts are read line by line, and images and diagrams are ignored. A
PDF line ending in a hyphen is joined to the next without a space ("two-" + "week"), which is
right for compounds and leaves a stray hyphen for automatic hyphenation ("manage-ment"). PDF
header/footer lines that are left out are listed after the import.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from compliance_graph.parsing.text import normalize

IMPORTER_VERSION = "importers-v1"
MAX_SECTION_CHARS = 3000  # longer sections are split at paragraph boundaries
_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(\S.{0,120})$")
_PAGE_NUMBER = re.compile(r"^(page|seite)?\s*\d+(\s*(/|of|von)\s*\d+)?$", re.IGNORECASE)


class DocumentImportError(ValueError):
    """The document cannot be imported (unsupported, empty, or no text layer)."""


@dataclass
class RawSection:
    heading: str
    paragraphs: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)  # "p. 3", "¶ 12"

    @property
    def text(self) -> str:
        return normalize(" ".join(self.paragraphs))


@dataclass
class ImportedDocument:
    title: str | None
    sections: list[RawSection]
    kind: str  # docx / pdf / markdown / text
    dropped: list[str] = field(default_factory=list)  # header/footer lines left out (PDF)


# --- readers ----------------------------------------------------------------------------------


def read_docx(path: Path) -> ImportedDocument:
    """Headings come from Word's heading styles; tables become one line per row."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(str(path))
    title = None
    sections: list[RawSection] = []
    preamble = RawSection("Text before the first heading")
    current = preamble
    for index, block in enumerate(document.iter_inner_content(), start=1):
        location = f"¶ {index}"
        if isinstance(block, Paragraph):
            text = normalize(block.text)
            style = (block.style.name if block.style is not None else "") or ""
            if not text:
                continue
            if style == "Title" and title is None:
                title = text
                continue
            if style.startswith("Heading"):
                current = RawSection(text)
                sections.append(current)
                current.locations.append(location)
                continue
            current.paragraphs.append(text)
            current.locations.append(location)
        elif isinstance(block, Table):
            for row in block.rows:
                cells: list[str] = []
                for cell in row.cells:
                    value = normalize(cell.text)
                    if value and (not cells or cells[-1] != value):  # merged cells repeat
                        cells.append(value)
                if cells:
                    current.paragraphs.append(" | ".join(cells))
                    current.locations.append(location)
    if preamble.paragraphs:
        sections.insert(0, preamble)
    return ImportedDocument(title, sections, "docx")


@dataclass
class _Line:
    page: int
    top: float
    text: str
    size: float
    bold: bool
    in_margin: bool


def _pdf_lines(path: Path) -> list[_Line]:
    import pdfplumber

    lines: list[_Line] = []
    with pdfplumber.open(str(path)) as pdf:
        for number, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False)
            rows: dict[int, list[dict]] = {}
            for w in words:
                rows.setdefault(round(w["top"] / 2), []).append(w)
            margin = page.height * 0.07
            for key in sorted(rows):
                row = sorted(rows[key], key=lambda w: w["x0"])
                text = normalize(" ".join(w["text"] for w in row))
                if not text:
                    continue
                top = row[0]["top"]
                lines.append(
                    _Line(
                        page=number,
                        top=top,
                        text=text,
                        size=round(max(w["size"] for w in row), 1),
                        bold=all("bold" in w["fontname"].lower() for w in row),
                        in_margin=top < margin or top > page.height - margin,
                    )
                )
    return lines


def _is_running(line: _Line, running: set[str], single_page: bool) -> bool:
    """Header/footer: a page number in the margin, a margin line repeated on at least half the
    pages, or (one-page documents, where nothing can repeat) a short line in the margin."""
    if not line.in_margin:
        return False
    if _PAGE_NUMBER.match(line.text) or re.sub(r"\d+", "#", line.text) in running:
        return True
    return single_page and len(line.text) <= 100


def _running_lines(lines: list[_Line]) -> set[str]:
    """Margin lines repeated on at least half the pages (digits ignored, so 'Page 3 of 9'
    repeats)."""
    pages = {line.page for line in lines}
    if len(pages) < 2:
        return set()
    seen: Counter[str] = Counter()
    for key in {(line.page, re.sub(r"\d+", "#", line.text)) for line in lines if line.in_margin}:
        seen[key[1]] += 1
    return {key for key, n in seen.items() if n >= max(2, len(pages) / 2)}


def read_pdf(path: Path) -> ImportedDocument:
    """Headings: lines set larger than the body text, or entirely bold, and short."""
    lines = _pdf_lines(path)
    if not lines:
        raise DocumentImportError(f"{path.name}: no text layer (scanned PDF? OCR is not supported)")
    running = _running_lines(lines)
    single_page = len({line.page for line in lines}) == 1
    body = [line for line in lines if not _is_running(line, running, single_page)]
    dropped = [line.text for line in lines if _is_running(line, running, single_page)]
    if not body:
        raise DocumentImportError(f"{path.name}: only header/footer text found")
    weights: Counter[float] = Counter()
    for line in body:
        weights[line.size] += len(line.text)
    body_size = weights.most_common(1)[0][0]
    largest = max(line.size for line in body)

    # Title: the run of largest-font lines at the top of page 1 (it may wrap over lines).
    title = None
    if largest >= body_size * 1.12:
        lead = 0
        while lead < len(body) and body[lead].page == 1 and body[lead].size == largest:
            lead += 1
        if lead:
            title = " ".join(line.text for line in body[:lead])
            body = body[lead:]

    sections: list[RawSection] = []
    preamble = RawSection("Text before the first heading")
    current = preamble
    previous_heading: _Line | None = None
    for line in body:
        is_heading = (
            len(line.text) <= 150
            and not line.text.endswith((".", ",", ";"))
            and (line.size >= body_size * 1.12 or (line.bold and line.size >= body_size))
        )
        if is_heading:
            if (
                previous_heading is not None
                and previous_heading.page == line.page
                and previous_heading.size == line.size
                and not current.paragraphs
            ):
                current.heading = f"{current.heading} {line.text}"  # wrapped heading
            else:
                current = RawSection(line.text)
                sections.append(current)
                current.locations.append(f"p. {line.page}")
            previous_heading = line
            continue
        previous_heading = None
        last = current.paragraphs[-1] if current.paragraphs else ""
        if last.endswith("-") and last[-2:-1].isalpha():
            current.paragraphs[-1] = last + line.text  # "two-" + "week" -> "two-week"
        else:
            current.paragraphs.append(line.text)
        if f"p. {line.page}" not in current.locations:
            current.locations.append(f"p. {line.page}")
    if preamble.paragraphs:
        sections.insert(0, preamble)
    return ImportedDocument(title, sections, "pdf", dropped)


def read_markdown(path: Path) -> ImportedDocument:
    title = None
    sections: list[RawSection] = []
    preamble = RawSection("Text before the first heading")
    current = preamble
    paragraph: list[str] = []
    line_no = 0

    def end_paragraph(line_no: int) -> None:
        if paragraph:
            current.paragraphs.append(normalize(" ".join(paragraph)))
            current.locations.append(f"line {line_no}")
            paragraph.clear()

    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if m := re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line):
            end_paragraph(line_no)
            if len(m.group(1)) == 1 and title is None and not sections:
                title = m.group(2)
                continue
            current = RawSection(m.group(2))
            sections.append(current)
        elif not line.strip():
            end_paragraph(line_no)
        else:
            paragraph.append(line.strip())
    end_paragraph(line_no + 1)
    if preamble.paragraphs:
        sections.insert(0, preamble)
    return ImportedDocument(title, sections, "markdown")


def read_text(path: Path) -> ImportedDocument:
    """Plain text: numbered lines without a final period ("3.2 Data quality") are headings."""
    sections: list[RawSection] = []
    preamble = RawSection("Text before the first heading")
    current = preamble
    paragraph: list[str] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        m = _NUMBERED_HEADING.match(stripped)
        if m and not stripped.endswith((".", ",", ";", ":")):
            if paragraph:
                current.paragraphs.append(normalize(" ".join(paragraph)))
                paragraph = []
            current = RawSection(stripped)
            sections.append(current)
            current.locations.append(f"line {line_no}")
        elif not stripped:
            if paragraph:
                current.paragraphs.append(normalize(" ".join(paragraph)))
                paragraph = []
        else:
            paragraph.append(stripped)
    if paragraph:
        current.paragraphs.append(normalize(" ".join(paragraph)))
    if preamble.paragraphs:
        sections.insert(0, preamble)
    return ImportedDocument(None, sections, "text")


READERS = {
    ".docx": read_docx,
    ".pdf": read_pdf,
    ".md": read_markdown,
    ".markdown": read_markdown,
    ".txt": read_text,
}


def read_document(path: Path) -> ImportedDocument:
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise DocumentImportError(
            f"{path.name}: unsupported file type (supported: {', '.join(sorted(READERS))})"
        )
    doc = reader(path)
    doc.sections = tidy(doc.sections)
    if not doc.sections:
        raise DocumentImportError(f"{path.name}: no text found")
    return doc


# --- structure ----------------------------------------------------------------------------------


def tidy(sections: list[RawSection]) -> list[RawSection]:
    """Merge headings without text into the next heading ("3 Risk › 3.1 Hazards"), then split
    sections longer than MAX_SECTION_CHARS at paragraph boundaries."""
    merged: list[RawSection] = []
    pending: list[str] = []
    for s in sections:
        heading = " ".join(s.heading.split())
        if not s.paragraphs:
            pending.append(heading)
            continue
        merged.append(RawSection(" › ".join([*pending, heading]), s.paragraphs, s.locations))
        pending = []
    out: list[RawSection] = []
    for s in merged:
        if len(s.text) <= MAX_SECTION_CHARS:
            out.append(s)
            continue
        parts: list[list[str]] = [[]]
        for p in (piece for paragraph in s.paragraphs for piece in _sentences_chunks(paragraph)):
            if parts[-1] and len(normalize(" ".join([*parts[-1], p]))) > MAX_SECTION_CHARS:
                parts.append([])
            parts[-1].append(p)
        for i, part in enumerate(parts, start=1):
            out.append(RawSection(f"{s.heading} (part {i} of {len(parts)})", part, s.locations))
    return out


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9(])")


def _sentences_chunks(paragraph: str) -> list[str]:
    """A paragraph longer than MAX_SECTION_CHARS, cut at sentence ends into pieces that fit.
    Joined with spaces, the pieces give the paragraph back unchanged."""
    if len(paragraph) <= MAX_SECTION_CHARS:
        return [paragraph]
    chunks: list[str] = [""]
    for sentence in _SENTENCE_END.split(paragraph):
        if chunks[-1] and len(chunks[-1]) + 1 + len(sentence) > MAX_SECTION_CHARS:
            chunks.append("")
        chunks[-1] = f"{chunks[-1]} {sentence}" if chunks[-1] else sentence
    return chunks


def _location(locations: list[str]) -> str:
    if not locations:
        return "–"
    first, last = locations[0], locations[-1]
    return first if first == last else f"{first} – {last}"


@dataclass
class DocumentMeta:
    product: str
    doc_key: str
    title: str | None
    doc_type: str
    version: str
    valid_from: date
    supersedes: str | None = None
    change_note: str | None = None


_HEADING_LINE = re.compile(r"^## \d+\.\s")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")


def to_markdown(source: Path, doc: ImportedDocument, meta: DocumentMeta) -> str:
    """The canonical document (front matter + numbered sections) with import provenance."""
    if not _KEY.match(meta.doc_key) or not _KEY.match(meta.version):
        raise DocumentImportError(
            "doc_key and version may only contain letters, digits, '.', '_', '-'"
        )
    title = meta.title or doc.title or source.stem
    fields = {
        "synthetic": "false",
        "product": meta.product,
        "doc_key": meta.doc_key,
        "title": title,
        "doc_type": meta.doc_type,
        "version": meta.version,
        "valid_from": meta.valid_from.isoformat(),
        "supersedes": meta.supersedes,
        "change_note": meta.change_note,
        "source_file": source.name,
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "imported_with": f"{IMPORTER_VERSION} ({doc.kind})",
        "imported_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    lines = ["---"]
    for key, value in fields.items():
        if value:
            lines.append(f"{key}: {' '.join(str(value).split())}")
    lines += ["---", ""]
    for number, s in enumerate(doc.sections, start=1):
        lines.append(f"## {number}. {s.heading}")
        lines.append(f"<!-- source: {_location(s.locations)} -->")
        lines.append("")
        for p in s.paragraphs:
            if _HEADING_LINE.match(p) or p.startswith("<!-- source:"):
                # The loader would read this paragraph as structure; changing the text is not
                # an option (quotes are verified against it), so stop and say why.
                raise DocumentImportError(
                    f"Section {number}: a paragraph starts like a section heading or source "
                    f"marker ({p[:40]!r}); edit the source document."
                )
            lines += [p, ""]
    return "\n".join(lines)


def section_summary(doc: ImportedDocument) -> list[tuple[str, int, str]]:
    """(heading, characters, location) per section, for a human check after import."""
    return [(s.heading, len(s.text), _location(s.locations)) for s in doc.sections]
