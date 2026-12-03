"""Run requirement extraction over a regulation's units, with caching and provenance."""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from compliance_graph import prompts
from compliance_graph.config import PROJECT_ROOT
from compliance_graph.extraction.quotes import (
    is_verbatim,
    locate,
    narrowest_provision,
    quote_problems,
)
from compliance_graph.extraction.schema import ExtractionResult, requirement_uid
from compliance_graph.extraction.units import ExtractionUnit, extraction_units
from compliance_graph.graph.load import provision_uid
from compliance_graph.llm import AttemptRecord, StructuredOutputError, call_structured
from compliance_graph.parsing.model import ParsedRegulationVersion
from compliance_graph.providers.base import LLMProvider, ProviderError
from compliance_graph.sources.registry import RegulationSpec

PROMPT_VERSION = "extract-v1"
PROMPT_NAMES = ("extract_system", "extract_user", "retry_feedback", "schema_section")


class StoredRequirement(BaseModel):
    uid: str
    unit_uid: str
    provision_uid: str  # the unit's provision (STATES)
    quoted_provision_uid: str  # narrowest provision containing the quote (QUOTES)
    path: str
    quoted_path: str
    statement: str
    actor: str
    actor_explicit: bool
    actor_basis_uid: str | None  # provision that makes an implicit actor responsible
    modality: str
    source_quote: str
    quote_start: int
    quote_end: int
    references: list[str]


class UnitOutcome(BaseModel):
    unit_uid: str
    provision_uid: str
    path: str
    text_sha256: str
    cached: bool
    attempts: int
    # Quote grounding before any feedback retry: how often the model copies verbatim unaided.
    first_attempt_quotes: int = 0
    first_attempt_verbatim: int = 0
    error: str | None = None
    requirements: list[StoredRequirement] = []


class ExtractionRunRecord(BaseModel):
    run_id: str
    regulation_key: str
    celex: str
    provider: str
    model: str
    prompt_version: str
    prompt_sha: str
    git_rev: str
    started_at: datetime
    finished_at: datetime | None = None
    units: list[UnitOutcome] = []

    @property
    def requirements(self) -> list[StoredRequirement]:
        return [r for u in self.units for r in u.requirements]

    @property
    def failures(self) -> list[UnitOutcome]:
        return [u for u in self.units if u.error]


def git_rev() -> str:
    try:
        out = subprocess.run(
            ["git", "describe", "--always", "--dirty"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _cache_path(cache_dir: Path, model: str, prompt_sha: str, unit: ExtractionUnit) -> Path:
    key = "|".join([model, prompt_sha, unit.uid, unit.text_sha256, sha_of(unit.context)])
    return cache_dir / "extraction" / f"{hashlib.sha256(key.encode()).hexdigest()}.json"


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _to_stored(
    result: ExtractionResult, unit: ExtractionUnit, spec: RegulationSpec, celex: str
) -> list[StoredRequirement]:
    stored = []
    basis_uid = (
        provision_uid(celex, spec.implicit_actor.basis) if spec.implicit_actor is not None else None
    )
    for req in result.requirements:
        span = locate(req.source_quote, unit.text)
        assert span is not None, "quotes are verified before results are accepted"
        quoted = narrowest_provision(req.source_quote, unit.provision)
        implicit = not req.actor_explicit and spec.implicit_actor is not None
        stored.append(
            StoredRequirement(
                uid=requirement_uid(unit.uid, req.source_quote, req.actor, req.modality),
                unit_uid=unit.uid,
                provision_uid=unit.provision_uid,
                quoted_provision_uid=provision_uid(celex, quoted.canonical_id),
                path=unit.path,
                quoted_path=quoted.path,
                statement=req.statement,
                actor=req.actor,
                actor_explicit=req.actor_explicit,
                actor_basis_uid=basis_uid
                if implicit and req.actor == spec.implicit_actor.actor  # type: ignore[union-attr]
                else None,
                modality=req.modality,
                source_quote=req.source_quote,
                quote_start=span[0],
                quote_end=span[1],
                references=req.references,
            )
        )
    return stored


def render_prompts(unit: ExtractionUnit, spec: RegulationSpec) -> tuple[str, str]:
    """(system, user) prompt for one unit, exactly as every backend receives it."""
    implicit = f"the {spec.implicit_actor.actor}" if spec.implicit_actor else "the regulated party"
    system = prompts.render("extract_system", implicit_actor=implicit)
    user = prompts.render(
        "extract_user",
        regulation=f"{spec.short_name} ({spec.celex_base})",
        path=unit.path,
        context=unit.context,
        text=unit.text,
    )
    return system, user


def extract_unit(
    unit: ExtractionUnit,
    spec: RegulationSpec,
    provider: LLMProvider,
    *,
    max_retries: int,
) -> tuple[ExtractionResult, list[AttemptRecord]]:
    system, user = render_prompts(unit, spec)
    result = call_structured(
        provider,
        system,
        user,
        ExtractionResult,
        max_retries=max_retries,
        check=lambda r: quote_problems(r, unit.text, unit.uid),
    )
    return result.value, result.attempts


def first_attempt_quote_stats(attempts: list[AttemptRecord], text: str) -> tuple[int, int]:
    """(quotes, verbatim quotes) in the first answer, before any feedback."""
    if not attempts:
        return 0, 0
    try:
        data = json.loads(attempts[0].raw)
        quotes = [r["source_quote"] for r in data["requirements"] if isinstance(r, dict)]
    except (ValueError, KeyError, TypeError):
        return 0, 0
    quotes = [q for q in quotes if isinstance(q, str)]
    return len(quotes), sum(1 for q in quotes if is_verbatim(q, text))


def run_extraction(
    version: ParsedRegulationVersion,
    spec: RegulationSpec,
    provider: LLMProvider,
    cache_dir: Path,
    *,
    max_retries: int = 1,
    force: bool = False,
    only: Iterable[str] | None = None,
    on_unit: Callable[[UnitOutcome], None] | None = None,
) -> ExtractionRunRecord:
    prompt_sha = prompts.fingerprint(*PROMPT_NAMES)
    started = datetime.now(UTC)
    record = ExtractionRunRecord(
        run_id=f"{started:%Y%m%dT%H%M%SZ}-{spec.key}-{prompt_sha[:6]}-{uuid.uuid4().hex[:6]}",
        regulation_key=spec.key,
        celex=version.celex,
        provider=provider.name,
        model=provider.model,
        prompt_version=PROMPT_VERSION,
        prompt_sha=prompt_sha,
        git_rev=git_rev(),
        started_at=started,
    )
    wanted = set(only) if only is not None else None
    units = extraction_units(version, spec)
    if wanted is not None:
        units = [u for u in units if u.provision.canonical_id in wanted]

    for unit in units:
        path = _cache_path(cache_dir, provider.model, prompt_sha, unit)
        outcome = UnitOutcome(
            unit_uid=unit.uid,
            provision_uid=unit.provision_uid,
            path=unit.path,
            text_sha256=unit.text_sha256,
            cached=False,
            attempts=0,
        )
        try:
            if path.exists() and not force:
                cached = json.loads(path.read_text(encoding="utf-8"))
                result = ExtractionResult.model_validate(cached["result"])
                if quote_problems(result, unit.text, unit.uid):
                    raise StructuredOutputError("cached result no longer matches the text", [])
                outcome.cached, outcome.attempts = True, cached["attempts"]
                outcome.first_attempt_quotes, outcome.first_attempt_verbatim = cached["first"]
            else:
                result, attempts = extract_unit(unit, spec, provider, max_retries=max_retries)
                outcome.attempts = len(attempts)
                first = first_attempt_quote_stats(attempts, unit.text)
                outcome.first_attempt_quotes, outcome.first_attempt_verbatim = first
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(
                        {
                            "result": result.model_dump(),
                            "attempts": outcome.attempts,
                            "first": list(first),
                        },
                        ensure_ascii=False,
                        indent=1,
                    ),
                    encoding="utf-8",
                )
            outcome.requirements = _to_stored(result, unit, spec, version.celex)
        except (StructuredOutputError, ProviderError) as exc:
            outcome.error = str(exc)
            failed_attempts = getattr(exc, "attempts", [])
            outcome.attempts = outcome.attempts or len(failed_attempts)
            first = first_attempt_quote_stats(failed_attempts, unit.text)
            outcome.first_attempt_quotes, outcome.first_attempt_verbatim = first
        record.units.append(outcome)
        if on_unit is not None:
            on_unit(outcome)

    record.finished_at = datetime.now(UTC)
    return record


def save_record(record: ExtractionRunRecord, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{record.run_id}__{record.model.replace('/', '_').replace(':', '_')}.json"
    path.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def load_record(path: Path) -> ExtractionRunRecord:
    return ExtractionRunRecord.model_validate_json(path.read_text(encoding="utf-8"))
