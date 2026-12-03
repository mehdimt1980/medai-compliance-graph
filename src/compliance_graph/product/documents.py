"""Product technical-file documents: markdown with a front-matter header, one file per version.

Format::

    ---
    synthetic: true
    product: Doku-Assistent
    doc_key: DA-RMF-001
    title: Risk Management File (summary)
    doc_type: risk_management
    version: 1.1
    valid_from: 2026-09-15
    supersedes: 1.0          # optional: the version this one replaces
    change_note: ...         # optional
    ---
    ## 1. Section heading
    Section text ...

Documents in this repository must declare ``synthetic: true``. Real documents (imported with
``cgraph product import``, ``synthetic: false``) are accepted only from a folder outside the
repository or under the git-ignored ``data/private/`` (see ``real_documents_allowed``). Imported
documents also carry ``source_file``, ``source_sha256``, ``imported_with`` and ``imported_at``,
and a ``<!-- source: p. 3 – p. 4 -->`` line under each heading with the section's location in
the source file.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from compliance_graph.parsing.model import sha256_text
from compliance_graph.parsing.text import normalize

_HEADING = re.compile(r"^## (\d+)\.\s+(.+)$")
_SOURCE = re.compile(r"^<!-- source: (.+) -->$")
_PROVENANCE = ("source_file", "source_sha256", "imported_with", "imported_at")
_REQUIRED = ("product", "doc_key", "title", "doc_type", "version", "valid_from")


class DocumentError(ValueError):
    """A technical-file document is malformed or inconsistent."""


class ProductSection(BaseModel):
    id: str  # "<doc_key>@<version>#<number>"
    label: str  # "DA-RMF-001 v1.1 §2"
    number: str
    heading: str
    text: str
    text_sha256: str
    source_location: str | None = None  # imported documents: pages / paragraphs in the source


class ProductDocument(BaseModel):
    id: str  # "<doc_key>@<version>"
    product: str
    doc_key: str
    title: str
    doc_type: str
    version: str
    valid_from: date
    valid_to: date | None = None  # set when a later version supersedes this one
    supersedes: str | None = None  # version string of the replaced document
    change_note: str | None = None
    source_path: str
    sha256: str
    sections: list[ProductSection]
    synthetic: bool = True
    provenance: dict[str, str] = {}  # import provenance (source file, hash, importer, time)


def _front_matter(text: str, path: Path) -> tuple[dict[str, str], str]:
    if not text.startswith("---\n"):
        raise DocumentError(f"{path.name}: missing front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise DocumentError(f"{path.name}: unterminated front matter")
    fields: dict[str, str] = {}
    for line in text[4:end].splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise DocumentError(f"{path.name}: bad front-matter line {line!r}")
        fields[key.strip()] = value.strip()
    return fields, text[end + 5 :]


def real_documents_allowed(directory: Path, project_root: Path) -> bool:
    """Real (non-synthetic) documents may be loaded from outside the repository or from the
    git-ignored data/private/ folder, never from a tracked folder."""
    directory, project_root = directory.resolve(), project_root.resolve()
    private = project_root / "data" / "private"
    return not directory.is_relative_to(project_root) or directory.is_relative_to(private)


def parse_document(
    path: Path, root: Path | None = None, allow_real: bool = False
) -> ProductDocument:
    raw = path.read_bytes()
    fields, body = _front_matter(raw.decode("utf-8"), path)
    synthetic = fields.get("synthetic")
    if synthetic not in ("true", "false"):
        raise DocumentError(f"{path.name}: front matter must say synthetic: true or false")
    if synthetic == "false" and not allow_real:
        raise DocumentError(
            f"{path.name}: a real (non-synthetic) document; load it from data/private/ or a "
            "folder outside the repository"
        )
    missing = [k for k in _REQUIRED if not fields.get(k)]
    if missing:
        raise DocumentError(f"{path.name}: missing {', '.join(missing)}")

    doc_id = f"{fields['doc_key']}@{fields['version']}"
    sections: list[ProductSection] = []
    current: tuple[str, str] | None = None
    buffer: list[str] = []
    location: str | None = None

    def flush() -> None:
        if current is None:
            if normalize(" ".join(buffer)):
                raise DocumentError(f"{path.name}: text before the first section")
            return
        number, heading = current
        text = normalize(" ".join(buffer))
        if not text:
            raise DocumentError(f"{path.name}: section {number} is empty")
        sections.append(
            ProductSection(
                id=f"{doc_id}#{number}",
                label=f"{fields['doc_key']} v{fields['version']} §{number}",
                number=number,
                heading=heading,
                text=text,
                text_sha256=sha256_text(text),
                source_location=location,
            )
        )

    for line in body.splitlines():
        if m := _HEADING.match(line):
            flush()
            current, buffer, location = (m.group(1), m.group(2).strip()), [], None
        elif (m := _SOURCE.match(line)) and current is not None and not normalize(" ".join(buffer)):
            location = m.group(1)
        else:
            buffer.append(line)
    flush()

    numbers = [int(s.number) for s in sections]
    if numbers != list(range(1, len(numbers) + 1)):
        raise DocumentError(f"{path.name}: sections must be numbered 1..n, got {numbers}")
    return ProductDocument(
        id=doc_id,
        product=fields["product"],
        doc_key=fields["doc_key"],
        title=fields["title"],
        doc_type=fields["doc_type"],
        version=fields["version"],
        valid_from=date.fromisoformat(fields["valid_from"]),
        supersedes=fields.get("supersedes") or None,
        change_note=fields.get("change_note") or None,
        source_path=str(path.relative_to(root) if root else path),
        sha256=hashlib.sha256(raw).hexdigest(),
        sections=sections,
        synthetic=synthetic == "true",
        provenance={k: fields[k] for k in _PROVENANCE if fields.get(k)},
    )


def load_technical_file(
    directory: Path, root: Path | None = None, allow_real: bool = False
) -> list[ProductDocument]:
    """Parse every document in ``directory`` and close superseded validity intervals."""
    docs = [parse_document(p, root, allow_real) for p in sorted(directory.glob("*.md"))]
    if not docs:
        raise DocumentError(f"No documents in {directory}")
    by_id = {d.id: d for d in docs}
    if len(by_id) != len(docs):
        raise DocumentError("Duplicate document id (doc_key@version)")
    if len({d.product for d in docs}) != 1:
        raise DocumentError("A technical file must describe exactly one product")
    for doc in docs:
        if doc.supersedes is None:
            continue
        old = by_id.get(f"{doc.doc_key}@{doc.supersedes}")
        if old is None:
            raise DocumentError(f"{doc.id} supersedes unknown version {doc.supersedes}")
        if old.valid_from >= doc.valid_from:
            raise DocumentError(f"{doc.id} must start after the version it supersedes")
        if old.valid_to is not None:
            raise DocumentError(f"{old.id} is superseded twice")
        old.valid_to = doc.valid_from
    return docs


def current_documents(docs: list[ProductDocument]) -> list[ProductDocument]:
    return [d for d in docs if d.valid_to is None]
