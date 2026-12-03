"""Orchestrates fetch -> parse -> processed JSON for one regulation."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from compliance_graph.parsing.consolidated import ParseError, parse_regulation
from compliance_graph.parsing.model import ParsedRegulationVersion
from compliance_graph.sources import cellar
from compliance_graph.sources.registry import RegulationSpec

USER_AGENT = "medai-compliance-graph/0.1 (research prototype)"


def http_client() -> httpx.Client:
    return httpx.Client(timeout=120.0, headers={"User-Agent": USER_AGENT})


def fetch(spec: RegulationSpec, raw_dir: Path, celex: str | None = None) -> cellar.RawDocumentMeta:
    with http_client() as client:
        target = celex or cellar.latest_consolidated(client, spec.celex_base)
        return cellar.download(client, target, spec.celex_base, raw_dir)


def latest_downloaded(spec: RegulationSpec, raw_dir: Path) -> str | None:
    prefix = "0" + spec.celex_base[1:] + "-"
    metas = sorted(raw_dir.glob(f"{prefix}*.meta.json"))
    return metas[-1].name.removesuffix(".meta.json") if metas else None


def processed_path(processed_dir: Path, celex: str) -> Path:
    return processed_dir / f"{celex}.json"


def parse_and_store(
    spec: RegulationSpec, raw_dir: Path, processed_dir: Path, celex: str
) -> ParsedRegulationVersion:
    content, meta = cellar.load_raw(raw_dir, celex)
    parsed, issues = parse_regulation(content, spec, meta)
    if issues:
        raise ParseError(f"{len(issues)} parse issue(s) in {celex}", issues)
    processed_dir.mkdir(parents=True, exist_ok=True)
    processed_path(processed_dir, celex).write_text(
        parsed.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return parsed


def load_processed(processed_dir: Path, celex: str) -> ParsedRegulationVersion:
    path = processed_path(processed_dir, celex)
    return ParsedRegulationVersion.model_validate(json.loads(path.read_text(encoding="utf-8")))


def all_processed(spec: RegulationSpec, processed_dir: Path) -> list[ParsedRegulationVersion]:
    """Every processed text version of this regulation (OJ original and consolidated)."""
    suffix = spec.celex_base[1:]
    out = []
    for path in sorted(processed_dir.glob("*.json")):
        stem = path.stem
        if stem == spec.celex_base or stem.startswith(f"0{suffix}-"):
            out.append(load_processed(processed_dir, stem))
    return out


def latest_processed(spec: RegulationSpec, processed_dir: Path) -> str | None:
    prefix = "0" + spec.celex_base[1:] + "-"
    files = sorted(processed_dir.glob(f"{prefix}*.json"))
    return files[-1].stem if files else None
