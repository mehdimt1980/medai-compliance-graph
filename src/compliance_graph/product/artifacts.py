"""Model and dataset versions of a product, and which document sections describe them.

A technical file can stay unchanged while the thing it describes changes: a new model version,
a retrained classifier, an extended test set. The registry (``artifacts.json`` next to the
documents) lists every model and dataset version with its release date, and the sections that
state results for a *specific* version (measured accuracy, dataset size and origin). When a
newer version is released, evidence from those sections no longer describes what is deployed:
the requirement it supported becomes *outdated*, without anyone rereading the documents.

Sections that describe a process ("accuracy is measured per release") are not linked: they stay
valid across releases.

Format::

    {
      "synthetic": true,
      "product": "Doku-Assistent",
      "artifacts": [
        {"kind": "model", "key": "note-generator", "name": "...", "version": "1.0",
         "released": "2026-01-15", "sha256": null, "evaluated_on": ["dataset:test-set@1.0"]},
        {"kind": "model", "key": "note-generator", "version": "1.1", "released": "2026-11-01",
         "supersedes": "1.0", "change_note": "..."}
      ],
      "described_by": [
        {"artifact": "model:note-generator@1.0", "sections": ["DA-IFU-001@1.0#3"],
         "note": "performance figures measured with this version"}
      ]
    }
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from compliance_graph.product.documents import ProductDocument

ArtifactKind = Literal["model", "dataset"]
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]"
_REF = re.compile(rf"^(model|dataset):({_NAME}{{0,60}})@({_NAME}{{0,20}})$")


class ArtifactError(ValueError):
    """The artifact registry is malformed or inconsistent with the technical file."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ArtifactVersion(_Strict):
    kind: ArtifactKind
    key: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
    version: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,20}$")
    released: date
    name: str | None = None  # defaults to the name of an earlier version of the same key
    supersedes: str | None = None
    change_note: str | None = None
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")  # weights / manifest
    evaluated_on: list[str] = []  # dataset refs "dataset:<key>@<version>"

    @property
    def ref(self) -> str:
        return f"{self.kind}:{self.key}@{self.version}"


class Description(_Strict):
    artifact: str
    sections: list[str] = Field(min_length=1)
    note: str | None = None


class ArtifactRegistry(_Strict):
    synthetic: bool
    product: str
    artifacts: list[ArtifactVersion] = Field(min_length=1)
    described_by: list[Description] = []


class ResolvedArtifact(BaseModel):
    ref: str  # "model:note-generator@1.1"
    id: str  # "<product>/model:note-generator@1.1" (product-scoped graph id)
    kind: ArtifactKind
    key: str
    name: str
    version: str
    valid_from: date
    valid_to: date | None  # release date of the version that superseded it
    supersedes: str | None  # ref of the previous version
    change_note: str | None
    sha256: str | None
    evaluated_on: list[str]
    described_by: dict[str, str | None]  # section id -> note


def load_registry(
    path: Path, docs: list[ProductDocument], allow_real: bool = False
) -> list[ResolvedArtifact]:
    """Parse and check the registry against the loaded documents. Descriptions carry over to
    sections with identical text in other versions of the same document (as evidence does)."""
    try:
        registry = ArtifactRegistry.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, json.JSONDecodeError) as exc:
        raise ArtifactError(f"{path.name}: {exc}") from exc
    if not registry.synthetic and not allow_real:
        raise ArtifactError(
            f"{path.name}: a real product's registry; keep it in data/private/ or a folder "
            "outside the repository"
        )
    products = {d.product for d in docs}
    if products and registry.product not in products:
        raise ArtifactError(f"{path.name}: product {registry.product!r} has no documents here")

    by_ref = {a.ref: a for a in registry.artifacts}
    if len(by_ref) != len(registry.artifacts):
        raise ArtifactError(f"{path.name}: duplicate artifact version")
    names: dict[tuple[str, str], str] = {}
    superseded_on: dict[str, date] = {}
    for a in sorted(registry.artifacts, key=lambda a: a.released):
        names.setdefault((a.kind, a.key), a.name or a.key)
        if a.supersedes is None:
            continue
        old = by_ref.get(f"{a.kind}:{a.key}@{a.supersedes}")
        if old is None:
            raise ArtifactError(f"{a.ref} supersedes unknown version {a.supersedes}")
        if old.released >= a.released:
            raise ArtifactError(f"{a.ref} must be released after {old.ref}")
        if old.ref in superseded_on:
            raise ArtifactError(f"{old.ref} is superseded twice")
        superseded_on[old.ref] = a.released
    for a in registry.artifacts:
        for ref in a.evaluated_on:
            if not ref.startswith("dataset:") or ref not in by_ref:
                raise ArtifactError(f"{a.ref}: evaluated_on {ref!r} is not a registered dataset")

    sections = {s.id: (d, s) for d in docs for s in d.sections}
    described: dict[str, dict[str, str | None]] = {ref: {} for ref in by_ref}
    for desc in registry.described_by:
        if not _REF.match(desc.artifact) or desc.artifact not in by_ref:
            raise ArtifactError(f"described_by: unknown artifact {desc.artifact!r}")
        for sid in desc.sections:
            if sid not in sections:
                raise ArtifactError(f"described_by {desc.artifact}: unknown section {sid!r}")
            doc, section = sections[sid]
            for other_doc in docs:  # identical text in other versions describes the same
                if other_doc.doc_key != doc.doc_key:
                    continue
                for other in other_doc.sections:
                    if other.id == sid or other.text_sha256 == section.text_sha256:
                        described[desc.artifact].setdefault(other.id, desc.note)

    return [
        ResolvedArtifact(
            ref=a.ref,
            id=f"{registry.product}/{a.ref}",
            kind=a.kind,
            key=a.key,
            name=a.name or names[(a.kind, a.key)],
            version=a.version,
            valid_from=a.released,
            valid_to=superseded_on.get(a.ref),
            supersedes=f"{a.kind}:{a.key}@{a.supersedes}" if a.supersedes else None,
            change_note=a.change_note,
            sha256=a.sha256,
            evaluated_on=a.evaluated_on,
            described_by=described[a.ref],
        )
        for a in sorted(registry.artifacts, key=lambda a: (a.kind, a.key, a.released))
    ]
