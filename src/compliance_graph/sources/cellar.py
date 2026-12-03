"""Download regulation texts and metadata from the Publications Office (Cellar).

EUR-Lex's HTML pages sit behind a bot challenge for scripted clients; Cellar serves the same
official documents by CELEX number via HTTP content negotiation, plus a public SPARQL endpoint
for metadata (consolidated versions, amending acts).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

from compliance_graph.sources.registry import eurlex_url

CELLAR_RESOURCE = "http://publications.europa.eu/resource/celex/{celex}"
SPARQL_ENDPOINT = "https://publications.europa.eu/webapi/rdf/sparql"
_CELEX_RE = re.compile(r"^[0-9][0-9]{4}[A-Z]{1,2}[0-9]{4}(-[0-9]{8})?(R\([0-9]{2}\))?$")
_XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"


class SourceError(RuntimeError):
    """A download or metadata lookup failed or returned something unexpected."""


class AmendingAct(BaseModel):
    celex: str
    title: str | None = None
    date: str | None = None
    relation: str  # "amends" | "corrects"


class RawDocumentMeta(BaseModel):
    """Provenance of one downloaded document, stored next to the raw file."""

    celex: str
    celex_base: str
    title: str | None
    source_url: str
    cellar_url: str
    content_type: str
    retrieved_at: datetime
    sha256: str
    amending_acts: list[AmendingAct]
    # Start of this text version: OJ publication date for an original act (from Cellar);
    # consolidated versions carry it in their CELEX suffix instead.
    oj_publication_date: str | None = None


def validate_celex(celex: str) -> str:
    if not _CELEX_RE.match(celex):
        raise SourceError(f"Not a CELEX number we accept: {celex!r}")
    return celex


def _sparql(client: httpx.Client, query: str) -> list[dict[str, str]]:
    try:
        response = client.get(
            SPARQL_ENDPOINT,
            params={"query": query},
            headers={"Accept": "application/sparql-results+json"},
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SourceError(f"Cellar SPARQL request failed: {exc}") from exc
    bindings = response.json()["results"]["bindings"]
    return [{k: v["value"] for k, v in row.items()} for row in bindings]


def consolidated_versions(client: httpx.Client, celex_base: str) -> list[str]:
    """CELEX numbers of all consolidated versions of ``celex_base``, oldest first."""
    validate_celex(celex_base)
    query = f"""
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    SELECT DISTINCT ?celex WHERE {{
      ?base cdm:resource_legal_id_celex "{celex_base}"^^<{_XSD_STRING}> .
      ?c cdm:act_consolidated_consolidates_resource_legal ?base ;
         cdm:resource_legal_id_celex ?celex .
    }}"""
    # A consolidated version of act 3YYYYXNNNN has CELEX 0YYYYXNNNN-YYYYMMDD. The relation also
    # returns other acts that this act amended, so keep only our own consolidations.
    prefix = "0" + celex_base[1:] + "-"
    return sorted(r["celex"] for r in _sparql(client, query) if r["celex"].startswith(prefix))


def latest_consolidated(client: httpx.Client, celex_base: str) -> str:
    versions = consolidated_versions(client, celex_base)
    if not versions:
        raise SourceError(f"No consolidated version of {celex_base} found in Cellar.")
    return versions[-1]


def amending_acts(client: httpx.Client, celex_base: str) -> list[AmendingAct]:
    """Acts that amend or correct ``celex_base``, with English titles where available."""
    validate_celex(celex_base)
    query = f"""
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    SELECT DISTINCT ?celex ?rel ?date ?title WHERE {{
      ?target cdm:resource_legal_id_celex "{celex_base}"^^<{_XSD_STRING}> .
      {{ ?w cdm:resource_legal_amends_resource_legal ?target . BIND("amends" AS ?rel) }}
      UNION
      {{ ?w cdm:resource_legal_corrects_resource_legal ?target . BIND("corrects" AS ?rel) }}
      ?w cdm:resource_legal_id_celex ?celex .
      OPTIONAL {{ ?w cdm:work_date_document ?date }}
      OPTIONAL {{
        ?e cdm:expression_belongs_to_work ?w ;
           cdm:expression_uses_language
             <http://publications.europa.eu/resource/authority/language/ENG> ;
           cdm:expression_title ?title
      }}
    }}"""
    acts: dict[str, AmendingAct] = {}
    for row in _sparql(client, query):
        acts.setdefault(
            row["celex"],
            AmendingAct(
                celex=row["celex"],
                title=row.get("title"),
                date=row.get("date"),
                relation=row["rel"],
            ),
        )
    return sorted(acts.values(), key=lambda a: (a.date or "", a.celex))


def work_title(client: httpx.Client, celex: str) -> str | None:
    validate_celex(celex)
    query = f"""
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    SELECT ?title WHERE {{
      ?w cdm:resource_legal_id_celex "{celex}"^^<{_XSD_STRING}> .
      ?e cdm:expression_belongs_to_work ?w ;
         cdm:expression_uses_language
           <http://publications.europa.eu/resource/authority/language/ENG> ;
         cdm:expression_title ?title .
    }} LIMIT 1"""
    rows = _sparql(client, query)
    return rows[0]["title"] if rows else None


def oj_publication_date(client: httpx.Client, celex: str) -> str | None:
    validate_celex(celex)
    query = f"""
    PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
    SELECT ?date WHERE {{
      ?w cdm:resource_legal_id_celex "{celex}"^^<{_XSD_STRING}> ;
         cdm:official-journal-act_date_publication ?date .
    }} LIMIT 1"""
    rows = _sparql(client, query)
    return rows[0]["date"] if rows else None


def raw_paths(raw_dir: Path, celex: str) -> tuple[Path, Path]:
    return raw_dir / f"{celex}.xhtml", raw_dir / f"{celex}.meta.json"


def download(client: httpx.Client, celex: str, celex_base: str, raw_dir: Path) -> RawDocumentMeta:
    """Download the English XHTML of ``celex`` and record its provenance."""
    validate_celex(celex)
    try:
        response = client.get(
            CELLAR_RESOURCE.format(celex=celex),
            headers={"Accept": "application/xhtml+xml", "Accept-Language": "eng"},
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise SourceError(f"Download of {celex} failed: {exc}") from exc
    content_type = response.headers.get("content-type", "")
    if "xhtml" not in content_type or not response.content:
        raise SourceError(f"Unexpected response for {celex}: {content_type!r}, empty body?")

    meta = RawDocumentMeta(
        celex=celex,
        celex_base=celex_base,
        title=work_title(client, celex_base),
        source_url=eurlex_url(celex),
        cellar_url=str(response.url),
        content_type=content_type,
        retrieved_at=datetime.now(UTC),
        sha256=hashlib.sha256(response.content).hexdigest(),
        amending_acts=amending_acts(client, celex_base),
        oj_publication_date=oj_publication_date(client, celex) if celex[0] == "3" else None,
    )
    raw_dir.mkdir(parents=True, exist_ok=True)
    doc_path, meta_path = raw_paths(raw_dir, celex)
    doc_path.write_bytes(response.content)
    meta_path.write_text(meta.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return meta


def load_raw(raw_dir: Path, celex: str) -> tuple[bytes, RawDocumentMeta]:
    doc_path, meta_path = raw_paths(raw_dir, celex)
    if not doc_path.exists() or not meta_path.exists():
        raise SourceError(f"{celex} not downloaded yet; run `cgraph fetch` first.")
    content = doc_path.read_bytes()
    meta = RawDocumentMeta.model_validate(json.loads(meta_path.read_text(encoding="utf-8")))
    if hashlib.sha256(content).hexdigest() != meta.sha256:
        raise SourceError(f"Checksum mismatch for {doc_path}; re-fetch it.")
    return content, meta
