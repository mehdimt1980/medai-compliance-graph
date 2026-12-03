"""Version history of a regulation: diffs between consecutive text versions.

Versions are ordered by ``version_date`` (OJ publication date for an original act, the
consolidation date for consolidated texts). A version's text is valid from its date until
the next version's date. Provisions are matched across versions by canonical id; "why" a
provision changed comes from the amendment markers of the newer text (which act inserted,
replaced or deleted it), resolved to the amending act's title from Cellar metadata.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from compliance_graph.parsing.model import ParsedProvision, ParsedRegulationVersion, sha256_text

Change = Literal["added", "removed", "changed", "unchanged"]


class ProvisionChange(BaseModel):
    canonical_id: str
    path: str
    change: Change
    own_text_changed: bool  # False when only children changed (containers)
    old_text: str | None
    new_text: str | None
    reasons: list[str]  # "32026R1744:REPLACED — Regulation (EU) 2026/1744 ... (Digital Omnibus)"


class VersionDiff(BaseModel):
    regulation_key: str
    old_celex: str
    new_celex: str
    old_date: str | None
    new_date: str | None
    changes: list[ProvisionChange]

    def material(self) -> list[ProvisionChange]:
        """Changes worth reporting: additions, removals and own-text changes."""
        return [c for c in self.changes if c.change != "unchanged" and c.own_text_changed]


def chain(versions: list[ParsedRegulationVersion]) -> list[ParsedRegulationVersion]:
    if any(v.version_date is None for v in versions):
        missing = [v.celex for v in versions if v.version_date is None]
        raise ValueError(f"Versions without a date cannot be ordered: {missing}")
    if len({v.celex_base for v in versions}) > 1:
        raise ValueError("All versions must belong to the same regulation")
    return sorted(versions, key=lambda v: v.version_date or "")


def _index(version: ParsedRegulationVersion) -> dict[str, ParsedProvision]:
    return {p.canonical_id: p for p in version.walk()}


def _parents(version: ParsedRegulationVersion) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in version.walk():
        for c in p.children:
            out[c.canonical_id] = p.canonical_id
    return out


def short_title(title: str | None, celex: str) -> str:
    """ "Regulation (EU) 2026/1744 of ... (Digital Omnibus on AI) (Text with EEA relevance)"
    -> "Regulation (EU) 2026/1744 (Digital Omnibus on AI)"."""
    if not title:
        return celex
    head = title.split(" of the ")[0].split(" of ")[0].strip()
    names = [
        n
        for n in re.findall(r"\(([^()]{8,})\)", title)
        if "EEA relevance" not in n and not n.startswith("EU")
    ]
    return f"{head} ({names[-1]})" if names else head


def _reasons(
    provision: ParsedProvision | None, version: ParsedRegulationVersion, actions: set[str] | None
) -> list[str]:
    if provision is None:
        return []
    titles = {a["celex"]: a.get("title") for a in version.amending_acts}
    out = []
    for m in provision.amendment_markers:
        if actions is not None and (m.action or "") not in actions:
            continue
        out.append(f"{m.action or 'amended'} by {short_title(titles.get(m.celex), m.celex)}")
    return list(dict.fromkeys(out))


def _nearest_existing_ancestor(
    cid: str, old_parents: dict[str, str], new_index: dict[str, ParsedProvision]
) -> ParsedProvision | None:
    """Walk up the *old* tree (canonical ids skip groups such as "Section A") to the first
    ancestor that still exists in the new version."""
    node = old_parents.get(cid)
    while node is not None:
        if node in new_index:
            return new_index[node]
        node = old_parents.get(node)
    return None


def diff_versions(old: ParsedRegulationVersion, new: ParsedRegulationVersion) -> VersionDiff:
    o, n = _index(old), _index(new)
    old_parents = _parents(old)
    changes: list[ProvisionChange] = []
    for cid, p in n.items():
        before = o.get(cid)
        if before is None:
            changes.append(
                ProvisionChange(
                    canonical_id=cid,
                    path=p.path,
                    change="added",
                    own_text_changed=True,
                    old_text=None,
                    new_text=p.text,
                    reasons=_reasons(p, new, None),
                )
            )
            continue
        if before.text_sha256 == p.text_sha256:
            change: Change = "unchanged"
            own = False
        else:
            change = "changed"
            own = sha256_text(before.text) != sha256_text(p.text)
        changes.append(
            ProvisionChange(
                canonical_id=cid,
                path=p.path,
                change=change,
                own_text_changed=own,
                old_text=before.text if change == "changed" else None,
                new_text=p.text if change == "changed" else None,
                reasons=_reasons(p, new, None) if change == "changed" else [],
            )
        )
    for cid, p in o.items():
        if cid in n:
            continue
        # A removed provision's reason sits on the container where the deletion marker is.
        ancestor = _nearest_existing_ancestor(cid, old_parents, n)
        changes.append(
            ProvisionChange(
                canonical_id=cid,
                path=p.path,
                change="removed",
                own_text_changed=True,
                old_text=p.text,
                new_text=None,
                reasons=_reasons(ancestor, new, {"DELETED"}),
            )
        )
    order = {cid: i for i, cid in enumerate([*n, *(c for c in o if c not in n)])}
    changes.sort(key=lambda c: order[c.canonical_id])
    return VersionDiff(
        regulation_key=new.regulation_key,
        old_celex=old.celex,
        new_celex=new.celex,
        old_date=old.version_date,
        new_date=new.version_date,
        changes=changes,
    )


def render_changes(diffs: list[VersionDiff], short_name: str) -> str:
    lines = [
        f"# {short_name}: what changed between text versions",
        "",
        "> Generated from the stored texts (Cellar). Consolidated texts are documentation tools "
        "without legal effect; only the Official Journal is authentic. Research prototype, not "
        "legal advice.",
        "",
    ]
    for d in diffs:
        material = d.material()
        lines += [
            f"## {d.old_celex} ({d.old_date}) → {d.new_celex} ({d.new_date})",
            "",
            f"{len(material)} material change(s) in the ingested scope.",
            "",
        ]
        if not material:
            continue
        lines += [
            "| Provision | Change | Why (amendment marker in the newer text) |",
            "|---|---|---|",
        ]
        for c in material:
            why = "; ".join(c.reasons) or "no marker in the scope (consequential change)"
            lines.append(f"| {c.path} | {c.change} | {why.replace('|', '/')} |")
        lines.append("")
    return "\n".join(lines) + "\n"
