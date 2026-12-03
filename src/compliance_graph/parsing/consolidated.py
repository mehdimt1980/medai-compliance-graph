"""Parse EUR-Lex consolidated-text XHTML into a provision tree.

The structure of the consolidated format (CLG style sheet) is explicit, so numbering is read
from markup, never guessed from free text:

- article ``div#art_N``: heading in ``div.eli-title``; numbered paragraphs are ``div.norm``
  with a ``span.no-parag`` label ("1.", "1a.") and the content in ``div.norm.inline-element``;
- points ``div.grid-container.grid-list``: label in the first column ("(a)", "(i)", "—"),
  content in the second (may nest further lists);
- annex ``div#anx_X``: numbered sections are two-cell tables (label cell "17.1.", content
  cell, nested for sub-sections); chapters are ``title-gr-seq-level-*`` headings "CHAPTER I";
- ``p.modref`` markers (▼M1, ▼B) say which act inserted or replaced the content that follows.

Anything unexpected (unknown label shape, duplicate id, numbering gap, title/id mismatch) is
reported as an issue; the CLI refuses to store a parse with issues.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Literal

from lxml import etree

from compliance_graph.parsing.model import (
    AmendmentMarker,
    ParsedProvision,
    ParsedRegulationVersion,
    ProvisionKind,
    sha256_text,
)
from compliance_graph.parsing.oj_adapter import adapt_oj, is_oj
from compliance_graph.parsing.text import drop_empty_parens, normalize
from compliance_graph.sources.cellar import RawDocumentMeta
from compliance_graph.sources.registry import RegulationSpec, ScopeItem

PARSER_VERSION = "consolidated-xhtml/1"
OJ_ADAPTER_VERSION = "oj-adapter/1"

_PAREN_LABEL = re.compile(r"^\(([0-9]+[a-z]*|[a-z]+)\)$")
_NUM_LABEL = re.compile(r"^([0-9]+[a-z]*(?:\.[0-9]+[a-z]*)*)\.?$")
_DASH_LABEL = re.compile(r"^[—–\-•]$")
_CHAPTER = re.compile(r"^CHAPTER\s+([IVXLC]+)$")
_PART = re.compile(r"^Section\s+([A-Z])\.?\s*(.*)$")
_NUMBERED_TITLE = re.compile(r"^([0-9]+(?:\.[0-9]+)*\.)\s+(.+)$")
_INLINE_NUMBER = re.compile(r"^([0-9]+)\.\s+(.+)$", re.DOTALL)
_GROUP_KINDS = frozenset({"chapter", "part"})
_ROMAN = re.compile(r"^(?=[ivxlc]+$)c{0,3}(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})$")
_SKIP_CLASSES = frozenset(
    {"arrow", "footnote", "reference", "disclaimer", "separator", "hd-modifiers"}
)
_TITLE_CLASSES = frozenset({"title-annex-2"} | {f"title-gr-seq-level-{n}" for n in range(1, 7)})


class ParseError(RuntimeError):
    def __init__(self, message: str, issues: list[str] | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []


def _local(el: etree._Element) -> str:
    return etree.QName(el).localname


def _classes(el: etree._Element) -> set[str]:
    return set((el.get("class") or "").split())


def _is_footnote_ref(el: etree._Element) -> bool:
    return _local(el) == "a" and (el.get("href") or "").startswith("#E")


def _raw_inline(el: etree._Element) -> str:
    """Text of ``el`` and its descendants (not its tail), without markers or footnote refs."""
    parts: list[str] = [el.text or ""]
    for child in el:
        if isinstance(child.tag, str) and not (
            _classes(child) & {"modref", "arrow"} or _is_footnote_ref(child)
        ):
            parts.append(_raw_inline(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _clean(text: str) -> str:
    return drop_empty_parens(normalize(text))


@dataclass(frozen=True)
class _Deletion:
    """Position of content deleted by an amending act (a "▼M… DELETED ———" marker)."""

    marker: AmendmentMarker


@dataclass(eq=False)
class _Node:
    canonical_id: str
    path: str
    kind: ProvisionKind
    label: str | None = None
    heading: str | None = None
    parts: list[str | _Node | _Deletion] = field(default_factory=list)
    markers: list[AmendmentMarker] = field(default_factory=list)
    partial: bool = False
    division: str | None = None
    parent: _Node | None = field(default=None, repr=False)

    @property
    def children(self) -> list[_Node]:
        return [p for p in self.parts if isinstance(p, _Node)]

    def contains(self, other: _Node) -> bool:
        node: _Node | None = other
        while node is not None:
            if node is self:
                return True
            node = node.parent
        return False

    def add_child(self, child: _Node) -> None:
        child.parent = self
        self.parts.append(child)

    def mark(self, marker: AmendmentMarker | None) -> None:
        if marker is not None and marker not in self.markers:
            self.markers.append(marker)

    def to_model(self) -> ParsedProvision:
        children = [c.to_model() for c in self.children]
        own = [p for p in self.parts if isinstance(p, str)]
        rendered: list[str] = []
        child_iter = iter(children)
        for part in self.parts:
            if isinstance(part, str):
                rendered.append(part)
            elif isinstance(part, _Node):
                child = next(child_iter)
                rendered.append(f"{child.label or ''} {child.full_text}".strip())
        text = "\n".join(own)
        full_text = "\n".join(r for r in rendered if r)
        return ParsedProvision(
            canonical_id=self.canonical_id,
            path=self.path,
            kind=self.kind,
            label=self.label,
            heading=self.heading,
            text=text,
            full_text=full_text,
            text_sha256=sha256_text(full_text),
            amendment_markers=self.markers,
            partial=self.partial,
            division=self.division,
            children=children,
        )


@dataclass
class _Ctx:
    base_celex: str
    marker: AmendmentMarker | None = None
    issues: list[str] = field(default_factory=list)
    seen_ids: set[str] = field(default_factory=set)
    pending_heading: str | None = None
    # Annex layout: sub-sections and points are often flat siblings after their section's
    # table rather than nested in it. They attach to the most recent section, by numbering.
    open_section: _Node | None = None
    sections: dict[str, _Node] = field(default_factory=dict)

    def read_marker(self, modref: etree._Element) -> AmendmentMarker | None:
        anchor = next((a for a in modref.iter() if _local(a) == "a"), None)
        title = (anchor.get("title") if anchor is not None else "") or ""
        celex, _, action = title.partition(":")
        celex = celex.strip()
        if not celex:
            self.issues.append(f"modref marker without CELEX: {etree.tostring(modref)[:120]!r}")
            return None
        if celex == self.base_celex:
            return None
        return AmendmentMarker(celex=celex, action=action.strip() or None)

    def set_marker_from(self, modref: etree._Element) -> None:
        self.marker = self.read_marker(modref)


# --------------------------------------------------------------------------------------------
# Structure detection


def _is_grid(el: etree._Element) -> bool:
    return _local(el) == "div" and {"grid-container", "grid-list"} <= _classes(el)


def _numbered_paragraph_label(el: etree._Element) -> etree._Element | None:
    if _local(el) != "div" or "norm" not in _classes(el):
        return None
    for child in el:
        if isinstance(child.tag, str) and "no-parag" in _classes(child):
            return child
    return None


def _table_rows(table: etree._Element) -> list[etree._Element]:
    rows = []
    for child in table:
        if not isinstance(child.tag, str):
            continue
        if _local(child) == "tr":
            rows.append(child)
        elif _local(child) in {"tbody", "thead"}:
            rows.extend(c for c in child if isinstance(c.tag, str) and _local(c) == "tr")
    return rows


def _label_table(el: etree._Element) -> tuple[str, etree._Element] | None:
    """A two-cell table whose first cell is a numbering label: (label, content cell)."""
    if _local(el) != "table":
        return None
    rows = _table_rows(el)
    if len(rows) != 1:
        return None
    cells = [c for c in rows[0] if isinstance(c.tag, str) and _local(c) == "td"]
    if len(cells) != 2:
        return None
    label = _clean(_raw_inline(cells[0]))
    if _NUM_LABEL.match(label) or _PAREN_LABEL.match(label) or _DASH_LABEL.match(label):
        return label, cells[1]
    return None


def _has_structure(el: etree._Element) -> bool:
    for d in el.iter():
        if d is el or not isinstance(d.tag, str):
            continue
        if (
            _is_grid(d)
            or _numbered_paragraph_label(d) is not None
            or "modref" in _classes(d)
            or _label_table(d) is not None
        ):
            return True
    return False


# --------------------------------------------------------------------------------------------
# Identity of child provisions


def _child_identity(
    parent: _Node, label: str, root: _Node, ctx: _Ctx
) -> tuple[str, str, ProvisionKind]:
    if _DASH_LABEL.match(label):
        n = sum(1 for c in parent.children if c.kind == "indent") + 1
        return f"{parent.canonical_id}.ind_{n}", f"{parent.path}, indent {n}", "indent"

    if m := _PAREN_LABEL.match(label):
        core = m.group(1)
        if parent.kind in {"point", "subpoint"}:
            kind: ProvisionKind = "subpoint"
            cid = f"{parent.canonical_id}.subpt_{core}"
        else:
            kind = "point"
            cid = f"{parent.canonical_id}.pt_{core}"
        if parent.kind in {"article", "annex"} | _GROUP_KINDS:
            base = root.path if parent.kind in _GROUP_KINDS else parent.path
            path = f"{base}, point ({core})"
        else:
            path = f"{parent.path}({core})"
        return cid, path, kind

    if m := _NUM_LABEL.match(label):
        core = m.group(1)
        if root.kind == "article":
            if parent.kind != "article":
                ctx.issues.append(f"{parent.path}: numbered label {label!r} below paragraph level")
            return f"{parent.canonical_id}.par_{core}", f"{parent.path}({core})", "paragraph"
        return f"{root.canonical_id}.sec_{core}", f"{root.path} §{core}", "section"

    ctx.issues.append(f"{parent.path}: unrecognised label {label!r}")
    safe = re.sub(r"[^0-9A-Za-z]+", "_", label).strip("_") or "x"
    return f"{parent.canonical_id}.x_{safe}", f"{parent.path} [{label}]", "point"


def _open_section_within(node: _Node, ctx: _Ctx) -> _Node | None:
    if ctx.open_section is not None and node.contains(ctx.open_section):
        return ctx.open_section
    return None


def _attach_point(parent: _Node, label: str, root: _Node, ctx: _Ctx) -> _Node:
    """Where a labelled item really belongs, given the flat consolidated layout.

    A numbered paragraph's later subparagraphs and points, and an annex section's content,
    are often siblings that follow it rather than its children. So unnumbered items attach to
    the most recent open paragraph/section below ``parent``, and annex sub-sections ("10.4.1.")
    to the section their number names.
    """
    if root.kind == "article":
        if _NUM_LABEL.match(label):
            return parent  # a new paragraph
        return _open_section_within(parent, ctx) or parent
    if (m := _NUM_LABEL.match(label)) and "." in m.group(1):
        prefix = m.group(1).rsplit(".", 1)[0]
        if prefix in ctx.sections and parent.contains(ctx.sections[prefix]):
            return ctx.sections[prefix]
        if parent.kind in _GROUP_KINDS and "." not in prefix:
            # Some annexes number a chapter's items 3.1, 3.2, ... without a "3." heading
            # (MDR Annex VIII Chapter II). Citations still say "Section 3.2", so group them
            # under an explicitly marked implicit section instead of failing.
            implicit = _Node(
                canonical_id=f"{root.canonical_id}.sec_{prefix}",
                path=f"{root.path} §{prefix}",
                kind="section",
                label=f"{prefix}.",
                heading=f"(implicit: the text numbers {prefix}.x without a section {prefix})",
            )
            _register(implicit, parent, ctx)
            ctx.sections[prefix] = implicit
            return implicit
        ctx.issues.append(f"{parent.path}: sub-section {label!r} without section {prefix}")
        return parent
    if _NUM_LABEL.match(label):
        return parent  # a new top-level section
    return _open_section_within(parent, ctx) or parent


def _text_target(node: _Node, ctx: _Ctx) -> _Node:
    """Unlabelled text after a section heading continues that section."""
    return _open_section_within(node, ctx) or node


def _register(child: _Node, parent: _Node, ctx: _Ctx) -> _Node:
    if child.canonical_id in ctx.seen_ids:
        ctx.issues.append(f"duplicate provision id {child.canonical_id} ({child.path})")
        child.canonical_id = f"{child.canonical_id}~dup{len(ctx.seen_ids)}"
    ctx.seen_ids.add(child.canonical_id)
    if ctx.pending_heading:
        child.heading, ctx.pending_heading = ctx.pending_heading, None
    child.mark(ctx.marker)
    parent.add_child(child)
    return child


def _new_inline_point(parent: _Node, number: str, root: _Node, ctx: _Ctx) -> _Node:
    """An annex list item whose number is part of its text ("11. Regulation (EU) 2017/745")."""
    child = _Node(
        canonical_id=f"{root.canonical_id}.pt_{number}",
        path=f"{root.path}, point {number}",
        kind="point",
        label=f"{number}.",
    )
    return _register(child, parent, ctx)


def _new_child(parent: _Node, label: str, root: _Node, ctx: _Ctx) -> _Node:
    parent = _attach_point(parent, label, root, ctx)
    cid, path, kind = _child_identity(parent, label, root, ctx)
    child = _register(_Node(canonical_id=cid, path=path, kind=kind, label=label), parent, ctx)
    if kind in {"section", "paragraph"}:
        ctx.sections[(child.label or "").rstrip(".")] = child
        ctx.open_section = child
    return child


# --------------------------------------------------------------------------------------------
# Walking


def _walk(container: etree._Element, node: _Node, root: _Node, ctx: _Ctx) -> None:
    """Walk ``container``'s mixed content, adding text parts and child provisions to ``node``."""
    target = node
    buf: list[str] = [container.text or ""]

    def flush() -> None:
        text = _clean("".join(buf))
        buf.clear()
        if text:
            owner = _text_target(target, ctx)
            owner.parts.append(text)
            owner.mark(ctx.marker)

    for el in container:
        if not isinstance(el.tag, str):
            buf.append(el.tail or "")
            continue
        if _local(el) in {"span", "a", "em", "strong", "sup", "sub", "i", "b"}:
            if not (_classes(el) & {"modref", "arrow"} or _is_footnote_ref(el)):
                buf.append(_raw_inline(el))
            buf.append(el.tail or "")
            continue
        flush()
        new_target = _block(el, target, root, ctx)
        if new_target is not None:
            target = new_target
        buf.append(el.tail or "")
    flush()


def _block(el: etree._Element, node: _Node, root: _Node, ctx: _Ctx) -> _Node | None:
    """Handle one block-level element. Returns a new target node when a chapter starts."""
    tag, cls = _local(el), _classes(el)
    if tag in {"hr", "col", "br"} or cls & _SKIP_CLASSES:
        return None
    if "modref" in cls:
        marker = ctx.read_marker(el)
        if marker is not None and marker.action == "DELETED":
            # Records the gap where the marker sits (the container of the deleted item, e.g.
            # the article), not on the open preceding paragraph; it does not become the
            # marker for the content that follows.
            node.parts.append(_Deletion(marker))
            node.mark(marker)
        else:
            ctx.marker = marker
        return None
    if cls & {"title-article-norm", "title-annex-1"} or "eli-title" in cls:
        return None  # read by the article/annex entry points
    if cls & _TITLE_CLASSES:
        return _title(el, node, root, ctx)

    if _is_grid(el):
        columns = [c for c in el if isinstance(c.tag, str) and _local(c) == "div"]
        if len(columns) != 2:
            ctx.issues.append(f"{node.path}: list item without two columns")
            return None
        child = _new_child(node, _clean(_raw_inline(columns[0])), root, ctx)
        _walk(columns[1], child, root, ctx)
        return None

    if (label_el := _numbered_paragraph_label(el)) is not None:
        child = _new_child(node, _clean(_raw_inline(label_el)), root, ctx)
        for content in el:
            if content is not label_el and isinstance(content.tag, str):
                # Through _block, so a point table directly inside the paragraph (OJ layout)
                # is recognised as a point instead of being walked into.
                _block(content, child, root, ctx)
        return None

    if root.kind == "annex" and (inline := _inline_numbered_item(el)) is not None:
        number, text = inline
        item = _new_inline_point(node, number, root, ctx)
        item.parts.append(text)
        return None

    if (labelled := _label_table(el)) is not None:
        label, cell = labelled
        child = _new_child(node, label, root, ctx)
        _walk(cell, child, root, ctx)
        return None

    if tag == "table":  # a genuine data table: keep its text, row by row
        owner = _text_target(node, ctx)
        for row in _table_rows(el):
            cells = [_clean(_raw_inline(c)) for c in row if isinstance(c.tag, str)]
            line = " | ".join(c for c in cells if c)
            if line:
                owner.parts.append(line)
                owner.mark(ctx.marker)
        return None

    _walk_as_block(el, node, root, ctx)
    return None


def _inline_numbered_item(el: etree._Element) -> tuple[str, str] | None:
    """A hanging-indent ``div`` holding one paragraph that starts with its number."""
    if _local(el) != "div" or "text-indent: -" not in (el.get("style") or ""):
        return None
    blocks = [c for c in el if isinstance(c.tag, str)]
    if len(blocks) != 1 or _local(blocks[0]) != "p" or _has_structure(blocks[0]):
        return None
    m = _INLINE_NUMBER.match(_clean(_raw_inline(blocks[0])))
    return (m.group(1), m.group(2)) if m else None


def _walk_as_block(el: etree._Element, node: _Node, root: _Node, ctx: _Ctx) -> None:
    if _has_structure(el):
        _walk(el, node, root, ctx)
        return
    text = _clean(_raw_inline(el))
    if text:
        owner = _text_target(node, ctx)
        owner.parts.append(text)
        owner.mark(ctx.marker)


def _title(el: etree._Element, node: _Node, root: _Node, ctx: _Ctx) -> _Node | None:
    text = _clean(_raw_inline(el))
    if not text:
        return None
    if (m := _CHAPTER.match(text)) and root.kind == "annex":
        roman = m.group(1)
        chapter = _Node(
            canonical_id=f"{root.canonical_id}.ch_{roman}",
            path=f"{root.path}, Chapter {roman}",
            kind="chapter",
            label=text,
        )
        if chapter.canonical_id in ctx.seen_ids:
            ctx.issues.append(f"duplicate chapter {chapter.canonical_id}")
        ctx.seen_ids.add(chapter.canonical_id)
        chapter.mark(ctx.marker)
        root.add_child(chapter)
        ctx.open_section = None
        return chapter
    if (m := _PART.match(text)) and root.kind == "annex":
        part = _Node(
            canonical_id=f"{root.canonical_id}.part_{m.group(1)}",
            path=f"{root.path}, Section {m.group(1)}",
            kind="part",
            label=f"Section {m.group(1)}",
            heading=m.group(2) or None,
        )
        _register(part, root, ctx)
        ctx.open_section = None
        return part
    if root.kind == "annex" and (m := _NUMBERED_TITLE.match(text)):
        # A numbered heading ("10. Chemical, physical and biological properties") opens a
        # section; its sub-sections and points follow as siblings.
        section = _new_child(node, m.group(1), root, ctx)
        section.heading = m.group(2)
        return None
    if node.kind in {"annex"} | _GROUP_KINDS and node.heading is None and not node.children:
        node.heading = text
    else:
        ctx.pending_heading = text
    return None


# --------------------------------------------------------------------------------------------
# Numbering validation


def _roman_value(s: str) -> int:
    values = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
    total = 0
    for a, b in zip(s, [*s[1:], ""], strict=True):
        v = values[a]
        total += -v if b and values[b] > v else v
    return total


def _seq_key(core: str, style: Literal["num", "alpha", "roman"]) -> tuple[int, str]:
    if style == "roman":
        return _roman_value(core), ""
    if style == "num":
        m = re.match(r"^([0-9]+)([a-z]*)$", core)
        assert m
        return int(m.group(1)), m.group(2)
    return ord(core[0]) - ord("a") + 1, core[1:]


def _label_core(node: _Node) -> str:
    label = node.label or ""
    if m := _PAREN_LABEL.match(label):
        return m.group(1)
    if m := _NUM_LABEL.match(label):
        return m.group(1).rsplit(".", 1)[-1]
    return label


def _after_deletion(node: _Node, out: set[str]) -> set[str]:
    """Ids of provisions directly preceded by a deletion marker (a numbering gap is expected)."""
    previous_was_deletion = False
    for part in node.parts:
        if isinstance(part, _Deletion):
            previous_was_deletion = True
        elif isinstance(part, _Node):
            if previous_was_deletion:
                out.add(part.canonical_id)
            # In the flat layout the marker may have been attached to the open previous item.
            previous_was_deletion = _ends_with_deletion(part)
            _after_deletion(part, out)
    return out


def _ends_with_deletion(node: _Node) -> bool:
    structural = [p for p in node.parts if not isinstance(p, str)]
    if not structural:
        return False
    last = structural[-1]
    return isinstance(last, _Deletion) or _ends_with_deletion(last)


def _check_run(
    nodes: list[_Node], where: str, strict_start: bool, ctx: _Ctx, gaps: set[str]
) -> None:
    if not nodes:
        return
    cores = [_label_core(n) for n in nodes]
    style: Literal["num", "alpha", "roman"]
    if all(c.isdigit() or re.match(r"^[0-9]+[a-z]*$", c) for c in cores):
        style = "num"
    elif nodes[0].kind == "subpoint" and all(_ROMAN.match(c) for c in cores):
        style = "roman"
    elif all(re.match(r"^[a-z]+$", c) for c in cores):
        style = "alpha"
    else:
        ctx.issues.append(f"{where}: mixed label styles {cores}")
        return
    keys = [_seq_key(c, style) for c in cores]
    if strict_start and keys[0] != (1, "") and nodes[0].canonical_id not in gaps:
        ctx.issues.append(f"{where}: numbering starts at {nodes[0].label!r}")
    for (prev, cur), node in zip(pairwise(keys), nodes[1:], strict=True):
        same_base = cur[0] == prev[0] and cur[1] > prev[1]
        next_base = cur[0] == prev[0] + 1 and cur[1] == ""
        deleted_between = node.canonical_id in gaps and cur > prev
        # Lists longer than 26 continue (z) -> (aa); inserted points use (ba) after (b).
        rollover = style == "alpha" and node.label == "(aa)" and prev == (26, "")
        if not (same_base or next_base or deleted_between or rollover):
            ctx.issues.append(f"{where}: numbering jumps to {node.label!r} ({node.path})")


def _validate(node: _Node, ctx: _Ctx, gaps: set[str]) -> None:
    for kind in ("paragraph", "point", "subpoint"):
        if node.kind in _GROUP_KINDS and kind == "point":
            continue  # numbered across groups; checked at annex level below
        run = [c for c in node.children if c.kind == kind]
        _check_run(run, f"{node.path} {kind}s", strict_start=True, ctx=ctx, gaps=gaps)
    sections = [c for c in node.children if c.kind == "section"]
    if node.kind == "section":
        for s in sections:
            parent_core = (node.label or "").rstrip(".")
            if (s.label or "").rstrip(".").rsplit(".", 1)[0] != parent_core:
                ctx.issues.append(f"{s.path} is nested under {node.path}")
        _check_run(sections, f"{node.path} sub-sections", strict_start=True, ctx=ctx, gaps=gaps)
    elif node.kind == "annex":
        # Numbering continues across groups: Chapter II of MDR Annex I starts at section 10,
        # Section B of AI Act Annex I at point 13.
        for kind in ("section", "point"):
            flat = [
                s
                for c in node.children
                for s in (c.children if c.kind in _GROUP_KINDS else [c])
                if s.kind == kind and (kind == "section" or s.parent is not node)
            ]
            _check_run(flat, f"{node.path} {kind}s", strict_start=True, ctx=ctx, gaps=gaps)
    for child in node.children:
        _validate(child, ctx, gaps)


# --------------------------------------------------------------------------------------------
# Entry points


def _preceding_marker(el: etree._Element, ctx: _Ctx) -> None:
    previous = el.xpath("preceding::*[contains(concat(' ', @class, ' '), ' modref ')][1]")
    ctx.marker = None
    if previous:
        ctx.set_marker_from(previous[0])


def _parse_article(el: etree._Element, element_id: str, ctx: _Ctx) -> _Node:
    number = element_id.removeprefix("art_")
    node = _Node(canonical_id=element_id, path=f"Art. {number}", kind="article")
    division = next(
        (a.get("id") for a in el.iterancestors() if (a.get("id") or "").startswith("cpt_")),
        None,
    )
    node.division = division
    title = next((d for d in el.iter() if "title-article-norm" in _classes(d)), None)
    if title is None or _clean(_raw_inline(title)) != f"Article {number}":
        ctx.issues.append(f"{element_id}: title does not read 'Article {number}'")
    heading = next((d for d in el.iter() if "stitle-article-norm" in _classes(d)), None)
    node.heading = _clean(_raw_inline(heading)) if heading is not None else None
    node.mark(ctx.marker)
    _walk(el, node, node, ctx)
    return node


def _parse_annex(el: etree._Element, element_id: str, ctx: _Ctx) -> _Node:
    roman = element_id.removeprefix("anx_")
    node = _Node(canonical_id=element_id, path=f"Annex {roman}", kind="annex")
    title = next((d for d in el.iter() if "title-annex-1" in _classes(d)), None)
    if title is None or _clean(_raw_inline(title)).upper() != f"ANNEX {roman}":
        ctx.issues.append(f"{element_id}: title does not read 'ANNEX {roman}'")
    node.mark(ctx.marker)
    _walk(el, node, node, ctx)
    return node


def _apply_include(node: _Node, include: set[str]) -> _Node | None:
    if node.canonical_id in include:
        return node
    kept_parts: list[str | _Node] = []
    for part in node.parts:
        if isinstance(part, _Node):
            kept = _apply_include(part, include)
            if kept is not None:
                kept_parts.append(kept)
        else:
            kept_parts.append(part)
    if not any(isinstance(p, _Node) for p in kept_parts):
        return None
    node.parts, node.partial = kept_parts, True
    return node


def parse_element(
    root: etree._Element, item: ScopeItem, base_celex: str
) -> tuple[ParsedProvision, list[str]]:
    matches = root.xpath("//*[@id=$id]", id=item.element_id)
    if len(matches) != 1:
        raise ParseError(f"Expected exactly one element with id {item.element_id!r}")
    el = matches[0]
    ctx = _Ctx(base_celex=base_celex)
    _preceding_marker(el, ctx)
    if item.element_id.startswith("art_"):
        node = _parse_article(el, item.element_id, ctx)
    elif item.element_id.startswith("anx_"):
        node = _parse_annex(el, item.element_id, ctx)
    else:
        raise ParseError(f"Unsupported scope element {item.element_id!r}")
    _validate(node, ctx, _after_deletion(node, set()))
    if item.include:
        missing = set(item.include) - ctx.seen_ids
        if missing:
            ctx.issues.append(f"{item.element_id}: included ids not found: {sorted(missing)}")
        filtered = _apply_include(node, set(item.include))
        if filtered is None:
            raise ParseError(f"Nothing of {item.element_id} left after include filter", ctx.issues)
        node = filtered
    return node.to_model(), ctx.issues


def parse_document(content: bytes) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
    return etree.fromstring(content, parser=parser)


def _disclaimer(root: etree._Element) -> str | None:
    el = next((d for d in root.iter() if "disclaimer" in _classes(d)), None)
    return _clean(_raw_inline(el)) if el is not None else None


def parse_regulation(
    content: bytes, spec: RegulationSpec, meta: RawDocumentMeta
) -> tuple[ParsedRegulationVersion, list[str]]:
    root = parse_document(content)
    provisions: list[ParsedProvision] = []
    issues: list[str] = []
    parser_version = PARSER_VERSION
    if is_oj(root):
        issues.extend(adapt_oj(root))
        parser_version = f"{PARSER_VERSION}+{OJ_ADAPTER_VERSION}"
    for item in spec.scope:
        provision, item_issues = parse_element(root, item, spec.celex_base)
        provisions.append(provision)
        issues.extend(item_issues)

    kind: Literal["oj", "consolidated"] = "consolidated" if meta.celex[0] == "0" else "oj"
    version_date = meta.oj_publication_date
    if m := re.search(r"-(\d{4})(\d{2})(\d{2})$", meta.celex):
        version_date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    parsed = ParsedRegulationVersion(
        regulation_key=spec.key,
        short_name=spec.short_name,
        celex_base=spec.celex_base,
        celex=meta.celex,
        kind=kind,
        version_date=version_date,
        title=meta.title,
        source_url=meta.source_url,
        cellar_url=meta.cellar_url,
        retrieved_at=meta.retrieved_at,
        raw_sha256=meta.sha256,
        parser_version=parser_version,
        amending_acts=[a.model_dump() for a in meta.amending_acts],
        scope=[
            item.element_id + (f" (only {', '.join(item.include)})" if item.include else "")
            for item in spec.scope
        ],
        disclaimer=_disclaimer(root),
        provisions=provisions,
    )
    return parsed, issues
