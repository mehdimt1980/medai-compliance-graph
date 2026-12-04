"""Model and dataset versions of a product, and which document sections describe them.

A technical file can stay unchanged while the thing it describes changes: a new model version,
a retrained classifier, an extended test set. The registry (``artifacts.json`` next to the
documents) lists every model and dataset version with its release date, and the sections that
state results for a *specific* version (measured accuracy, dataset size and origin). When a
newer version is released, evidence from those sections no longer describes what is deployed:
the requirement it supported becomes *outdated*, without anyone rereading the documents.

Sections that describe a process ("accuracy is measured per release") are not linked: they stay
valid across releases.

A training or data pipeline registers each new version itself (``register_version``, CLI
``cgraph product register-artifact``), with the SHA-256 of the weights or dataset files, so a
retrain cannot be forgotten: the same version with another hash is refused, and so is a new
version with an unchanged hash.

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

import hashlib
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
    names, superseded_on = _check_versions(registry, path.name)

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


def _check_versions(
    registry: ArtifactRegistry, where: str
) -> tuple[dict[tuple[str, str], str], dict[str, date]]:
    """Version chains, release order, content hashes and evaluation datasets. Returns the name
    of each (kind, key) and the date each superseded version was replaced."""
    by_ref = {a.ref: a for a in registry.artifacts}
    if len(by_ref) != len(registry.artifacts):
        raise ArtifactError(f"{where}: duplicate artifact version")
    names: dict[tuple[str, str], str] = {}
    superseded_on: dict[str, date] = {}
    for a in sorted(registry.artifacts, key=lambda a: a.released):
        names.setdefault((a.kind, a.key), a.name or a.key)
        if a.supersedes is None:
            continue
        old = by_ref.get(f"{a.kind}:{a.key}@{a.supersedes}")
        if old is None:
            raise ArtifactError(f"{a.ref} supersedes unknown version {a.supersedes}")
        if old.released > a.released:  # a same-day retrain is allowed
            raise ArtifactError(f"{a.ref} must be released on or after {old.ref}")
        if old.ref in superseded_on:
            raise ArtifactError(f"{old.ref} is superseded twice")
        superseded_on[old.ref] = a.released
    hashes: dict[tuple[str, str, str], str] = {}
    for a in registry.artifacts:
        for ref in a.evaluated_on:
            if not ref.startswith("dataset:") or ref not in by_ref:
                raise ArtifactError(f"{a.ref}: evaluated_on {ref!r} is not a registered dataset")
        if a.sha256 is not None:
            seen = hashes.setdefault((a.kind, a.key, a.sha256), a.ref)
            if seen != a.ref:
                raise ArtifactError(f"{a.ref} has the same content hash as {seen}")
    return names, superseded_on


# --- registration (called by a training or data pipeline) -------------------------------------


def content_sha256(path: Path) -> str:
    """SHA-256 of a weights file, or of a directory's manifest: one ``<sha256>  <relative
    path>`` line per file, sorted by path, so renaming or changing any file changes the hash."""
    if path.is_file():
        return _file_sha256(path)
    if not path.is_dir():
        raise ArtifactError(f"{path}: no such file or directory")
    files = sorted(
        (p for p in path.rglob("*") if p.is_file()), key=lambda p: p.relative_to(path).as_posix()
    )
    if not files:
        raise ArtifactError(f"{path}: empty directory")
    manifest = "".join(f"{_file_sha256(p)}  {p.relative_to(path).as_posix()}\n" for p in files)
    return hashlib.sha256(manifest.encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Registration(BaseModel):
    status: Literal["added", "unchanged"]
    ref: str
    supersedes: str | None  # ref of the version this one replaces
    sha256: str | None


def register_version(
    path: Path,
    version: ArtifactVersion,
    *,
    product: str | None = None,
    synthetic: bool = False,
    allow_real: bool = False,
    infer_supersedes: bool = True,
) -> Registration:
    """Add one model or dataset version to the registry at ``path`` (created if missing, which
    needs ``product``). Idempotent: registering the same version with the same content hash
    again changes nothing. A different hash under an existing version, or the same hash under a
    new version, is refused: a retrain is a new version, and an unchanged model is not.

    Without an explicit ``supersedes``, the new version replaces the latest version of the same
    kind and key (the one no other version supersedes)."""
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            registry = ArtifactRegistry.model_validate(data)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ArtifactError(f"{path.name}: {exc}") from exc
        if product is not None and product != registry.product:
            raise ArtifactError(f"{path.name} is the registry of {registry.product!r}")
        existing = registry.artifacts
    else:
        if product is None:
            raise ArtifactError(f"{path}: no registry yet; give the product to create one")
        data = {"synthetic": synthetic, "product": product, "artifacts": [], "described_by": []}
        existing = []
    if not data["synthetic"] and not allow_real:
        raise ArtifactError(
            f"{path}: a real product's registry; keep it in data/private/ or a folder outside "
            "the repository"
        )

    for a in existing:
        if a.ref == version.ref:
            if a.sha256 == version.sha256:
                return Registration(
                    status="unchanged", ref=a.ref, supersedes=a.supersedes, sha256=a.sha256
                )
            raise ArtifactError(
                f"{version.ref} is already registered with a different content hash; register "
                "the retrained model or changed dataset as a new version"
            )

    if version.supersedes is None and infer_supersedes:
        same = [a for a in existing if (a.kind, a.key) == (version.kind, version.key)]
        replaced = {a.supersedes for a in same if a.supersedes}
        heads = [a for a in same if a.version not in replaced]
        if len(heads) > 1:
            raise ArtifactError(
                f"{version.kind}:{version.key} has several latest versions "
                f"({', '.join(a.version for a in heads)}); say which one this replaces"
            )
        if heads:
            version = version.model_copy(update={"supersedes": heads[0].version})

    entry = version.model_dump(mode="json", exclude_none=True)
    if not entry.get("evaluated_on"):
        entry.pop("evaluated_on", None)
    order = [*_ENTRY_ORDER, *(k for k in entry if k not in _ENTRY_ORDER)]
    data["artifacts"].append({k: entry[k] for k in order if k in entry})
    try:
        _check_versions(ArtifactRegistry.model_validate(data), path.name)
    except ValueError as exc:  # ArtifactError and pydantic's ValidationError
        raise ArtifactError(str(exc)) from exc

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(dump_registry(data), encoding="utf-8")
    tmp.replace(path)  # atomic: a crashed pipeline never leaves half a registry
    return Registration(
        status="added",
        ref=version.ref,
        supersedes=f"{version.kind}:{version.key}@{version.supersedes}"
        if version.supersedes
        else None,
        sha256=version.sha256,
    )


_ENTRY_ORDER = (
    "kind",
    "key",
    "name",
    "version",
    "released",
    "supersedes",
    "change_note",
    "sha256",
    "evaluated_on",
)
_STRING_LIST = re.compile(r'\[\n\s*((?:"(?:[^"\\]|\\.)*",\n\s*)*"(?:[^"\\]|\\.)*")\n\s*\]')


def dump_registry(data: dict) -> str:
    """Two-space JSON with short string lists on one line (the hand-written layout)."""
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return _STRING_LIST.sub(lambda m: "[" + re.sub(r",\n\s*", ", ", m.group(1)) + "]", text)
