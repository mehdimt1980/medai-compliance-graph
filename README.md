# MedAI Compliance Graph

A knowledge-graph copilot for checking a medical AI product against the **EU AI Act**
(Regulation (EU) 2024/1689) and the **Medical Device Regulation** (Regulation (EU) 2017/745).

> **Research prototype. Not legal or regulatory advice.** This project is not a substitute for a
> notified body, a regulatory affairs professional or legal counsel. Extracted requirements,
> evidence links and assessments are machine-assisted and may be wrong or incomplete. Every
> output cites its source so that it can be checked by a qualified person.

## Status

Phases 1 and 2 of 5 are complete:

1. Regulation ingestion from official EU sources into Neo4j, LLM requirement extraction with
   provenance, a human review CLI and an extraction evaluation.
2. A synthetic technical file for the sibling project Doku-Assistent (a German clinical
   voice-to-documentation prototype), evidence linking, gap, outdated-evidence and
   contradiction analysis, and a planted-gap evaluation.

Later phases add "as of" temporal queries, cross-regulation overlaps, an agent with read-only
Cypher tools, an MCP server and a UI.

## Phase 2 results (synthetic technical file, planted gaps)

| Check | Result |
|---|---:|
| Planted gaps found (5 gaps over 9 requirements) | 5/5 |
| Outdated evidence found (only in a superseded document version) | 3/3 |
| Documented controls rated covered (no false gap) | 17/20 (3 rated *partial*) |
| Planted contradiction found (intended purpose vs IFU) | 1/1, no false contradictions in 92 pairs |

Report: [`evals/results/`](evals/results/); gap report:
[`reports/doku-assistent_gaps.md`](reports/doku-assistent_gaps.md); queries with their output:
[`docs/phase2_example_queries.md`](docs/phase2_example_queries.md). Caveats: the technical file
and its answer key were written by the same author (Claude) and the judgements were made by
Claude agents that did not see the key; it is a small, synthetic file, so these numbers show
that the pipeline works, not how it performs on a real technical file.

## What Phase 1 does

```
Cellar (Publications Office) ──fetch──> data/raw/*.xhtml + provenance
        │                                  │ parse (numbering from markup, validated)
        ▼                                  ▼
  SPARQL metadata               data/processed/<celex>.json  (committed; rebuilds the graph)
  (amending acts)                          │ ingest
                                           ▼
                Neo4j: Regulation ─ RegulationVersion ─ Provision tree (HAS_PART)
                                           │ extract (LLM, verbatim quotes, retry once)
                                           ▼
                Requirement ─STATES/QUOTES─ Provision, ─EXTRACTED_IN─ ExtractionRun,
                            ─ACTOR_BASIS─ Provision, ─REVIEWED─ ReviewEvent
```

- **Sources.** Texts are fetched by CELEX number from the Publications Office's Cellar
  endpoint (EUR-Lex's HTML answers scripted clients with a bot challenge). The latest
  consolidated versions are used: AI Act `02024R1689-20260727`, which includes Regulation
  (EU) 2026/1744 (Digital Omnibus on AI), and MDR `02017R0745-20261109`. Every provision
  stores CELEX, source URL, retrieval time and the amending act that last changed it.
- **Scope.** AI Act Art. 3, 6, 9–17, 113, Annexes I and IV; MDR Art. 10, Annex I Chapter I
  (GSPR 1–9) and Section 17, Annex II. Art. 3, Art. 113 and AI Act Annex I are stored for
  citation but not used for extraction.
- **Parsing.** Paragraph, point and section numbering is read from the markup, and gaps,
  duplicates and title mismatches fail the parse. A numbering gap is accepted only where the
  text carries a deletion marker (e.g. AI Act Art. 10(5), deleted by 2026/1744).
- **No legal facts from memory.** Application dates are stored only as the text of Art. 113;
  `valid_from` stays empty and is marked `unverified` until it is derived from stored text.
  Requirements phrased on the product ("Devices shall …") are attributed to the provider or
  manufacturer through an `ACTOR_BASIS` link to AI Act Art. 16(a) / MDR Art. 10(1).
- **Extraction.** Each paragraph or annex section is sent to an LLM with its enclosing
  context. Answers are validated with Pydantic, and every `source_quote` must be a verbatim
  substring of the provision. On failure the model gets one retry with the error, then the
  unit is recorded as failed. Requirements are keyed by provision, quote, actor and modality,
  so re-running creates no duplicates. Backends: Anthropic API, local Ollama, and a replay
  provider for answers produced by an agent session (provenance records which).
- **Review.** `cgraph review` shows each proposed requirement with its quote highlighted in
  the provision; accept, edit or reject. Decisions are stored as review events with the
  reviewer name; edits create a new requirement linked to the original. Nothing is deleted.
- **Evaluation.** A hand-written gold set for 12 provisions (6 AI Act, 6 MDR) with documented
  annotation guidelines (`evals/gold/README.md`). Scored by precision/recall with semantic
  matching at a calibrated threshold, plus a deterministic quote-overlap matcher.

## What Phase 2 does

```
data/product/doku-assistent/*.md ──load──> Product ─DOCUMENTED_BY─ Document (versions,
 (synthetic, versioned)                      SUPERSEDES, valid_from/valid_to) ─HAS_SECTION─ Section
assessment.json ──load──> Assessment ─CITES─ Provision|Section, ─IN_SCOPE─ Provision
                                         │ embed (e5) -> Neo4j vector indexes
                                         ▼
     per requirement: vector + BM25 full-text candidates (RRF) -> LLM judgement
       -> Section ─EVIDENCES {strength, quote, rationale, status, valid_from/to}─ Requirement
     per similar section pair (current docs) -> LLM judgement -> Section ─CONTRADICTS─ Section
                                         │
                                         ▼
     gap report: covered / partial / outdated / gap / not applicable, contradictions
```

- **Technical file.** Eight synthetic documents (intended purpose, IFU, risk management file in
  two versions, software development plan, architecture, data governance, human oversight,
  documentation index) in versioned markdown. Superseded versions get a closed validity
  interval; nothing is deleted.
- **Assessment, not a fact.** Whether the AI Act's high-risk requirements apply is an
  `Assessment` node with explicit assumptions (the stated intended purpose, the manufacturer's
  own MDR class), reasoning that cites stored provisions (AI Act Art. 6(1), Annex I point 11,
  Art. 16(a), Art. 113(c)(ii); MDR Art. 10(1)), and a scope of 18 provisions. It also states
  which actors and modalities it applies to, so duties of the Commission or notified bodies
  and permissions (`may`) are reported as *not applicable*, never as gaps.
- **Evidence linking.** Requirements and sections are embedded into Neo4j vector indexes.
  Candidates come from hybrid retrieval: vector search fused with Neo4j's BM25 full-text index
  by reciprocal-rank fusion, with unchanged sections of superseded versions collapsed. An LLM
  judges each requirement against 8 candidates (full / partial / none) with a verbatim quote
  from the section. Links are stored as `proposed`.
- **Statuses.** Covered (full evidence in a current document), partial, outdated (evidence
  only in superseded versions), gap (judged, no evidence), not applicable.
- **Contradictions.** Similar sections from different current documents are checked pairwise;
  a contradiction needs a verbatim quote from each side.

## Quick start

```bash
uv sync --extra embeddings             # embeddings only needed for the eval
cp .env.example .env                   # set CGRAPH_NEO4J_PASSWORD (and an API key to extract)
docker compose up -d                   # Neo4j 5.26 + APOC
uv run cgraph schema
uv run cgraph ingest -r ai_act --offline && uv run cgraph ingest -r mdr --offline
uv run cgraph extract -r ai_act --provider anthropic
uv run cgraph review
uv run cgraph eval-extraction
uv run cgraph product load             # technical file + assessment
uv run cgraph product embed
uv run cgraph product link-evidence --provider anthropic
uv run cgraph product find-contradictions --provider anthropic
uv run cgraph product gap-report
uv run cgraph product eval             # planted-gap eval
uv run pytest -m "not integration"     # offline unit tests
uv run pytest -m integration           # needs Docker
```

`--offline` rebuilds the graph from the committed `data/processed/` JSON; without it, the
texts are fetched from Cellar and parsed again.

## Sources and reuse

Regulation texts are retrieved from the Publications Office of the European Union (Cellar /
EUR-Lex). EU legal texts may be reused under the Commission's reuse policy (Commission
Decision 2011/833/EU), with the source acknowledged. Consolidated texts are documentation
tools without legal effect; only the texts published in the Official Journal are authentic.

Harmonised standards (e.g. ISO 13485, ISO 14971, IEC 62304) are copyrighted and are referenced
by number and title only. Their text is not included.

All product documentation in this repository is synthetic.
