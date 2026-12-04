# CLAUDE.md — project memory for MedAI Compliance Graph

## Goal
Portfolio project (GitHub: mehdimt1980) for healthcare-AI / enterprise-AI roles in Germany.
A knowledge-graph copilot (Neo4j, GraphRAG, agents, MCP) that shows whether a medical AI
product meets the EU AI Act (Regulation (EU) 2024/1689) and the MDR (Regulation (EU) 2017/745),
and where it does not. The product under assessment is the sibling project Doku-Assistent
(German clinical voice-to-documentation prototype); its technical file is synthetic (Phase 2).
It must read as professional engineering: clean code, tests, small commits, honest README.

## Hard constraints (never violate)
- **Not legal advice.** README and UI say: research prototype, not legal or regulatory advice,
  not a substitute for a notified body or regulatory expert.
- **Official sources only.** Regulation texts come from the Publications Office (Cellar /
  EUR-Lex). Every provision stores CELEX, source URL and retrieval time.
- **Standards are copyrighted** (ISO 13485, ISO 14971, IEC 62304, …): number + title only,
  never their text.
- **No legal facts from memory.** Application dates, classification rules etc. must trace to a
  stored provision. Unverified dates stay null with `validity_status: "unverified"`.
  The AI Act is amended by Regulation (EU) 2026/1744 (Digital Omnibus on AI, 8 July 2026);
  dates must come from the amended text, not from the 2024 original.
- **Classification is an assessment, never a fact**: reasoned, cited, with the intended purpose
  as an explicit assumption.
- **Provenance everywhere**: every Requirement and evidence link has source span, extraction
  method (llm / human), model, timestamp, review status.
- **LLM layer**: one `LLMProvider` protocol; backends Anthropic (key via env) and Ollama; a
  `FakeProvider` for tests. All output validated with Pydantic (+ semantic checks such as
  verbatim quotes); retry once with the error, then fail loudly.
- **Agent Cypher tools** (Phase 4) are read-only and parameterised; no string-built queries
  from model output; write clauses blocked on the agent path.
- **No secrets in the repo.** `.env` is git-ignored; `.env.example` documents every variable.
- Tests run without network or API keys. Integration tests need Docker (testcontainers).
- Code, docs and commit messages in English. Regulation texts in English for now.

## Graph model
```
(:Regulation {celex_base, short_name, title})
  -[:HAS_VERSION]->(:RegulationVersion {celex, kind: "oj"|"consolidated", version_date,
                     source_url, cellar_url, retrieved_at, sha256})
  -[:HAS_PROVISION]->(:Provision)          # top-level provisions of that version
(:RegulationVersion)-[:AMENDED_BY {source}]->(:Regulation)   # metadata from Cellar
(:Provision {uid, celex, regulation, canonical_id e.g. "art_9.par_2.pt_a",
             path e.g. "Art. 9(2)(a)" / "Annex I §17.2", kind, number, heading,
             text, full_text, text_sha256, valid_from, valid_to, validity_status})
  -[:HAS_PART {order}]->(:Provision)
(:Provision)-[:STATES]->(:Requirement)    # provision the extraction ran on
(:Requirement)-[:QUOTES]->(:Provision)    # narrowest provision containing the quote
(:Requirement {uid, statement, actor, modality, source_quote, quote_start, quote_end,
               extraction_method: "llm"|"human", model, review_status:
               proposed|accepted|rejected|superseded, created_at})
  -[:EXTRACTED_IN]->(:ExtractionRun {run_id, provider, model, prompt_version, prompt_sha,
                                      git_rev, started_at})
  -[:REVIEWED]->(:ReviewEvent {decision, reviewer, at, note})
(:Requirement)-[:REVISES]->(:Requirement) # human edit of an LLM requirement
(:Requirement)-[:REFERENCES]->(:Provision|:Standard|:Guidance)
(:Requirement)-[:OVERLAPS_WITH {rationale, confidence, method}]->(:Requirement)   # Phase 3
(:Product)-[:DOCUMENTED_BY]->(:Document)-[:HAS_SECTION]->(:Section)              # Phase 2
(:Section)-[:EVIDENCES {status, confidence, rationale, reviewed_by,
                        valid_from, valid_to, recorded_at}]->(:Requirement)
(:Document)-[:SUPERSEDES]->(:Document); (:Section)-[:CONTRADICTS]->(:Section)
(:Assessment {id, question, conclusion, assumptions, created_at})-[:CITES]->(...)
(:Standard {number, title}); (:Guidance {id, title, source_url})
```
- Provision `uid` = `<version celex>/<canonical_id>`; Requirement `uid` = hash of provision
  uid + normalised quote + actor + modality (MERGE key → idempotent extraction).
- Temporal rule: valid time (`valid_from/valid_to`) + recorded time (`recorded_at`). Never
  delete; close intervals or mark superseded.
- Actor enum: provider, deployer, manufacturer, authorised_representative, importer,
  distributor, notified_body, member_state, commission, other.
- Modality enum: shall, shall_not, should, may.

## Phases
1. Scaffold, Neo4j, schema, regulation ingestion, requirement extraction with provenance,
   review CLI, extraction eval.
2. Synthetic Doku-Assistent technical file (planted gaps + one contradiction), evidence
   linking, gap/contradiction queries, planted-gap eval.
3. Temporal "as of" queries, document versioning, cross-regulation overlaps, intended-purpose
   re-assessment.
4. Agent with read-only Cypher tools + MCP server.
5. UI, full eval report, README with architecture diagram, results table, demo GIF.

Work one phase at a time; stop and report at the end of each phase.

Status (2026-12-03): Phases 1-5 done.
- Phase 1: 282 requirements extracted by Claude Code agents (claude-opus-5-5, replay
  provider) because the Anthropic API key had no credit; all still `proposed`. The extraction
  gold set was drafted by Claude, so that eval carries an independence caveat.
- Phase 2: synthetic technical file, assessment ASM-DA-001, proposed EVIDENCES (+ copies onto
  identical sections of other versions) and 1 CONTRADICTS. Planted-gap eval: gaps 5/5,
  outdated 3/3, controls covered 17/20, contradiction 1/1. Never show
  evals/planted/answer_key.json or evals/gold/* to judging agents/models.
- Phase 3: AI Act OJ original (via parsing/oj_adapter.py) + 5 MDR consolidated versions;
  `law versions` diff/linking; curated application rules (data/legal/application_rules.json,
  verified against stored text); `law asof`; `product diff-docs`; AI Act<->MDR OVERLAPS_WITH
  (gold 10/11, negatives never reached the judge); what-if assessment ASM-DA-002 (Rule 11,
  MDR Art. 2(12)); `product review-links`.
- Phase 4: tools/catalog.py (13 read-only tools incl. artifact_versions, closed schemas, citable ids) + tools/guard.py
  (static checks, EXPLAIN query_type == "r", read transaction; LOAD CSV counts as read in
  Neo4j, so it is blocked statically); agent.py (final_answer must cite ids returned by tools;
  one retry, then AgentError); mcp_server.py (MCP SDK 2.x low-level Server; `cgraph mcp`);
  agent eval 17/17 by Claude Code agents via `cgraph agent tool --session` (tool_log.jsonl
  for grounding). Never show evals/gold/agent_questions.json to an answering agent.
- GraphRAG: `semantic_search` tool (vector + full text over requirements and sections, RRF,
  one-hop graph neighbourhood; `both` scope interleaves the two kinds). Retrieval eval
  (evals/gold/retrieval_questions.json, 16 questions by the tool's author): requirements
  hit@10 9/10 hybrid vs 6/10 search_provisions (MRR 0.55 vs 0.35); sections vector-only MRR
  0.88 > hybrid 0.73. Agent evals predate the tool.
- Independent checks with OpenAI gpt-6-luna (provider "openai"; JSON via Chat Completions,
  tools via the Responses API): extraction F1 0.89/0.86 (semantic/quote); agent eval 15, 16,
  14 of 17 (S05 answered from memory in 2 of 4 runs); planted gaps judged offline with
  --no-store: 4/5, 2/3, 15/20, 1/1. Run judges you only want to evaluate with --no-store.
- Phase 5: Streamlit UI (src/compliance_graph/ui/, `cgraph ui`, localhost, light theme;
  review buttons only with CGRAPH_UI_ALLOW_REVIEW=true); evals/REPORT.md (all evals);
  README rewritten (Mermaid architecture, results, limitations; phase notes in docs/phases.md);
  docs/demo.gif from built-in-browser screenshots; traceability matrix export (analysis/matrix.py,
  `product export-matrix`, UI download; formula-injection guard); scripts/rebuild_offline.sh rebuilds the graph
  without API keys by replaying data/agent answers. Clean-clone test: all evals identical except
  HNSW effects (3/160 overlap candidates without recorded answer, two retrieval ranks shifted;
  embeddings bit-identical).
- Real-document import: product/importers.py (docx/pdf/md/txt -> canonical markdown, text never
  rewritten, source_location per section, provenance front matter, synthetic: false), only from
  data/private/ (git-ignored) or outside the repo (documents.real_documents_allowed); products
  isolated (evidence/contradiction candidates, statuses, carry-over, matrix, as-of documents scoped
  by the assessment's Product; doc-id clash across products refused). Import round-trip eval
  49/49 Word and PDF after fixes found by its first run (PDF 30/49 first).
- Model/dataset versions: product/artifacts.py reads artifacts.json (versions, SUPERSEDES,
  EVALUATED_ON, sections that DESCRIBES an exact version; carried to identical text). Evidence
  from a section describing a superseded version is stale (EvidenceRef.stale, .valid) ->
  outdated, as of a date. Synthetic scenario: note-generator v1.1 (2026-11-01), test set v2.0
  (2026-11-15). Answer key v2 (changelog in the file): C05 -> O4, new O5. Planted eval v2:
  Claude 5/5, 5/5, 16/19, 1/1; GPT 4/5, 3/5, 14/19, 1/1. `product register-artifact`
  (register_version) lets a pipeline add a version with the SHA-256 of its weights/data
  (directory = manifest hash); idempotent, refuses a new hash under an old version and an old
  hash under a new one, infers supersedes from the latest version, atomic write keeping the
  file layout. Same-day supersede allowed.
- Known weaknesses: an outdated requirement with a weak current "partial" link shows as
  partial, not outdated; retrieval misses (Art. 14(4)(d) evidence, P07 overlap pair); changed
  sections of superseded documents are only judged if retrieval surfaced them; conditional
  obligations ("SMEs that opt ... shall") are not modelled; MDR application dates (Art. 123)
  are not ingested; MDR texts before 2024-07 use an older layout and are not parsed.

## Layout
```
src/compliance_graph/
  config.py        pydantic-settings, reads .env (CGRAPH_*)
  sources/         regulation registry (CELEX, scope), Cellar fetch + amendment metadata
  parsing/         EUR-Lex XHTML -> provision tree (numbering kept exactly), JSON model
  graph/           driver, schema (constraints/indexes), loaders, requirement store
  providers/       LLMProvider protocol + anthropic, ollama, fake
  llm.py           call_structured: validate -> feedback retry -> fail loudly
  prompts/         prompt templates (*.md)
  extraction/      requirement schema, verbatim-quote check, extractor
  review/          interactive review CLI
  evaluation/      gold loading, semantic matching, metrics, reports, planted-gap eval
  product/         technical-file documents (versioned markdown), importers (docx/pdf/md/txt),
                   Assessment
  evidence/        embeddings + hybrid retrieval (Neo4j vector + full-text, RRF), judging
  analysis/        requirement statuses (covered/partial/outdated/gap/not_applicable, as of a
                   date), gap report, as-of answers
  legal/           curated application rules, verified against stored text
  versions.py      diffs between text versions (why: amendment markers)
  tasks.py         generic validated LLM task runner (cache, export, replay check)
  tools/           read-only tool catalog + Cypher guard (shared by agent and MCP)
  agent.py         tool-calling compliance agent with grounded final answers
  mcp_server.py    MCP server over the tool catalog
  ui/              Streamlit app (app.py), read queries (data.py), pure views (views.py)
  cli.py           Typer CLI `cgraph`; cli_product.py `cgraph product ...`, cli_law.py
                   `cgraph law ...`, cli_agent.py `cgraph agent ...`; `cgraph mcp`
data/raw/          raw Cellar downloads (git-ignored)
data/processed/    parsed regulations as versioned JSON (committed; graph rebuilds offline)
evals/gold/        hand-written gold requirements + matching calibration pairs
data/product/      synthetic technical file + assessment.json
data/agent/        prompts answered by agent sessions (answers committed, prompts ignored)
data/judgements/   evidence/contradiction run records
evals/planted/     answer key of the planted-gap eval (never show it to a judge)
evals/results/     committed markdown eval reports
reports/           generated gap report
tests/             pytest; `-m integration` needs Docker
```

## Conventions
- Python ≥ 3.11, uv, Pydantic v2, pytest, ruff (lint + format, line length 100).
- Text normalisation only collapses whitespace / NBSP; never change quotes or dashes.
- Cypher always parameterised; constraints and indexes created with `IF NOT EXISTS`.
- Commits: small, imperative, conventional prefix (`feat:`, `test:`, `data:`, `docs:`,
  `chore:`, `eval:`).
- Run `uv run ruff check . && uv run ruff format --check . && uv run pytest` before committing.
- Sandbox note: in this environment sandboxed shell commands fail (user-namespace restriction);
  Docker and network commands run unsandboxed with approval.

## Commands
```bash
uv sync                                   # add --extra embeddings for the vector/eval parts
docker compose up -d                      # Neo4j 5.26 + APOC on bolt://localhost:7687
uv run cgraph schema                      # constraints + indexes, idempotent
uv run cgraph fetch --regulation ai_act   # download from Cellar into data/raw/
uv run cgraph ingest --regulation ai_act  # parse -> data/processed/*.json -> Neo4j
uv run cgraph extract --regulation ai_act --provider anthropic
# Agent-session extraction (no API): export prompts, answer them, check, replay
uv run cgraph export-prompts -r ai_act --out data/agent/prompts_ai_act.jsonl
uv run cgraph check-answers -r ai_act --answers data/agent/answers_ai_act.json --out fb.json
uv run cgraph extract -r ai_act --answers data/agent/answers_ai_act.json --answers-model claude-opus-5-5
uv run cgraph review
uv run cgraph eval-extraction
uv run cgraph product load && uv run cgraph product embed
uv run cgraph product link-evidence --provider anthropic   # or --export / --answers ... --check
uv run cgraph product find-contradictions --provider anthropic
uv run cgraph product gap-report && uv run cgraph product eval
uv run cgraph product export-matrix --as-of 2026-12-03   # Excel traceability matrix
uv run cgraph product register-artifact --kind model --key K --version V --content WEIGHTS
uv run cgraph product import FILE --product P --doc-key K --version V --valid-from D
uv run cgraph product eval-import                        # Word/PDF round trip (LibreOffice)
uv run cgraph law versions -r ai_act && uv run cgraph law rules
uv run cgraph law asof --date 2027-09-01
uv run cgraph product overlaps && uv run cgraph product eval-overlaps
uv run cgraph product compare ASM-DA-001 ASM-DA-002 && uv run cgraph product review-links
uv run cgraph agent ask "..." --provider anthropic   # or: agent tool NAME 'JSON' --session ID
uv run cgraph agent eval --provider anthropic        # or --answers FILE --answers-model M
uv run cgraph agent eval-retrieval                   # semantic_search vs full text, no LLM
uv run cgraph mcp                                    # MCP server (stdio)
uv run cgraph ui                                     # Streamlit UI on localhost:8501
./scripts/rebuild_offline.sh                         # whole graph from committed files, no keys
uv run pytest -m "not integration"        # fast, offline
uv run pytest -m integration              # needs Docker
```
