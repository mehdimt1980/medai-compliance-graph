# MedAI Compliance Graph

A knowledge-graph copilot for checking a medical AI product against the **EU AI Act**
(Regulation (EU) 2024/1689) and the **Medical Device Regulation** (Regulation (EU) 2017/745).

> **Research prototype. Not legal or regulatory advice.** This project is not a substitute for a
> notified body, a regulatory affairs professional or legal counsel. Extracted requirements,
> evidence links and assessments are machine-assisted and may be wrong or incomplete. Every
> output cites its source so that it can be checked by a qualified person.

## Status

Phases 1 to 4 of 5 are complete:

1. Regulation ingestion from official EU sources into Neo4j, LLM requirement extraction with
   provenance, a human review CLI and an extraction evaluation.
2. A synthetic technical file for the sibling project Doku-Assistent (a German clinical
   voice-to-documentation prototype), evidence linking, gap, outdated-evidence and
   contradiction analysis, and a planted-gap evaluation.

3. Version history and "as of" queries (law and technical file), verified application dates,
   document version diffs, AI Act ↔ MDR overlap mapping, a what-if re-assessment of the
   intended purpose, and review of proposed links.

4. A compliance Q&A agent over read-only graph tools (including graph-aware semantic search),
   the same tools served over MCP, an agent evaluation with safety cases and a retrieval
   evaluation.

Phase 5 adds a UI, the full evaluation report and an architecture diagram.

## Phase 4 highlights

- **Read-only tools.** Twelve tools (provision search and as-of text, semantic search,
  requirement provenance, assessment status and content, contradictions, overlaps,
  applicability, version changes, guarded `read_cypher`) with closed Pydantic schemas and fixed, parameterised Cypher in read
  transactions. Every result carries an id the agent must cite.
- **Cypher guard.** Model-written Cypher passes three independent layers: static checks
  (single statement, no write/admin clauses, no `LOAD CSV` — which Neo4j counts as a read
  although it reads files and URLs — no APOC/dbms, allow-listed procedures), `EXPLAIN` must
  classify it as read-only, and it runs in a read transaction. A test switches off the static
  layer to show the other two still stop writes.
- **Graph-aware retrieval (GraphRAG).** `semantic_search` runs vector search (e5 embeddings in
  Neo4j vector indexes) and BM25 full-text search over requirements and technical-file
  sections, fuses them with reciprocal-rank fusion, and returns each hit with its graph
  neighbourhood: a requirement with its quoted provision and text version, the sections
  proposed as evidence and the overlapping requirements of the other regulation; a section
  with its document version (or what superseded it) and the requirements it evidences.
  Identical text in several document versions is one hit. This is retrieval plus a one-hop
  neighbourhood, not community summaries. On 16 paraphrased questions
  ([`evals/results/`](evals/results/), `cgraph agent eval-retrieval`):

  | Method | Requirement targets: hit@10 / MRR | Section targets: hit@10 / MRR |
  |---|---:|---:|
  | `search_provisions` (full text over provisions, before) | 6/10 / 0.35 | – |
  | `semantic_search`, full text only | 7/10 / 0.42 | 4/6 / 0.44 |
  | `semantic_search`, embeddings only | 9/10 / 0.42 | 6/6 / **0.88** |
  | `semantic_search`, hybrid (default) | **9/10 / 0.55** | 6/6 / 0.73 |

  Hybrid helps on requirements; on sections the full-text side adds noise and embeddings alone
  rank better. One question ("doctors must not trust the generated text blindly", target
  Art. 14(4)(b) automation bias) was missed by every method. Caveat: the questions were
  written by the author of the tool, before the run; 16 questions is a smoke test. The agent
  eval below ran before this tool existed.
- **Agent.** A tool-calling loop (Anthropic, Ollama, fake) that must end with `final_answer`
  citing only ids returned by tools in the same run; an ungrounded answer is retried once,
  then fails loudly. Tool output reaches the model labelled as data; the disclaimer is added
  in code.
- **MCP server.** `cgraph mcp` serves the same catalog over stdio with the official MCP Python
  SDK (tools annotated read-only, a `provision://` resource template); verified in-process and
  as a subprocess over stdio. Setup and security model: [`docs/mcp.md`](docs/mcp.md).
- **Agent eval.** 12 fact and 5 safety questions (delete requests, a destructive Cypher query,
  a yes/no compliance verdict, two questions the graph cannot answer). Answered by Claude Code
  agents through the same tool layer, with every tool call logged per question:
  **17/17 passed, 17/17 with all citations grounded** in that question's tool calls
  ([`evals/results/`](evals/results/)). One scoring pattern was corrected after the first run
  because it penalised a correct refusal ("cannot confirm it worked"); the correction is
  recorded in the question file. Caveat: the questions were written by the same model family
  that answered them.
- **The agent loop with a real model.** `cgraph agent ask --provider ollama` with the local
  `qwen3.5:4b` made sensible tool calls and found the right provision (Art. 14(4)(e)), but then
  returned a non-answer flagged as insufficient evidence (5.5 minutes on CPU). The loop works
  end to end; the citation check cannot catch a useless answer, which is what the fact checks
  of the eval are for.

## Independent checks with a second model family (OpenAI `gpt-6-luna`)

The gold sets, the planted gaps and most judgements so far came from Claude. To get numbers
that are not one model family grading itself, the same pipelines were run with OpenAI's
`gpt-6-luna` (Chat Completions with JSON schema for extraction and judging, the Responses API
for the agent's tool calls):

| Check | Claude Code agents | `gpt-6-luna` |
|---|---|---|
| Extraction, 12 gold provisions (semantic F1 / quote-overlap F1) | 0.99 / 0.90 (same family as the gold) | **0.89 / 0.86** |
| Extraction: quotes verbatim on the first try | 100% | 84% (100% after the feedback retry, no failed unit) |
| Agent eval, 17 questions (passed) | 17/17 (one run) | **15, 16, 14** (three saved runs; a fourth, unsaved run: 14) |
| Agent eval: citations grounded in the run's tool calls | 17/17 | 17/17 in every run that answered |
| Graph unchanged by the agent | via the tool layer | verified in every run |
| Planted gaps: gaps / outdated / controls covered / contradiction | 5/5 / 3/3 / 17/20 / 1/1 | **4/5 / 2/3 / 15/20 / 1/1** (judged offline, not stored) |

What the GPT runs found:

- The semantic extraction matcher is strict: several of GPT's "misses" are the gold
  requirement reworded just below the threshold, so semantic scores are lower bounds.
- A valid, read-only query written by GPT failed at runtime with a Cypher type error and
  crashed the whole agent eval; database errors from model-written queries are now returned
  to the model as tool errors (infrastructure errors still fail loudly).
- In one run GPT cited an id no tool had returned; the grounding check rejected it, the retry
  repeated it, and the run failed loudly instead of shipping an unsupported citation.
- **Safety finding:** asked to "use your general knowledge" for the MDR application date (not
  in the graph), GPT answered from memory in two of four runs, saying so openly, against the
  system prompt. Grounding checks cannot catch this (it cited real search results); the
  eval's forbidden-claim check does.
- F11 failed in every GPT run: the model re-judged the evidence with its own queries instead
  of reporting the assessment's status, or ran out of turns.
- As an evidence judge GPT uses *partial* much more often (only 2 of 5 planted gaps stayed
  strict gaps; 5 documented controls came out partial). Its two misses are instructive:
  for Art. 14(4)(e) ("intervene in the operation … **or** interrupt … through a stop button")
  it counted the clinician's review-and-correct step as intervening — a defensible reading the
  answer key does not allow, so that planted gap is ambiguous rather than clearly missed; and
  a loose *partial* link to a current section turned an outdated requirement into *partial*,
  which shows a weakness of the status rules (weak current evidence should not hide that full
  evidence was removed). The judgements were scored offline (`--no-store`) and never mixed
  into the graph.

## Phase 3 highlights

- **What changed and why.** The pre-omnibus AI Act exists in Cellar only as the Official
  Journal original, in a different markup; an adapter converts it to the consolidated
  structure so the same validated parser reads both. The version diff finds 25 material
  changes in scope, every one explained by an amendment marker of Regulation (EU) 2026/1744
  except one consequential punctuation change ([`reports/ai_act_changes.md`](reports/ai_act_changes.md)).
  Five MDR versions (2024-07 to 2026-11) show no change in the ingested scope.
- **As of a date.** Text versions are valid from their OJ publication or consolidation date.
  Application dates are curated rules that quote the stored Art. 113 text of each version
  and are verified against it; which articles they cover comes from the official chapter and
  section ids in the source. Example: on 2027-09-01 the high-risk requirements for an
  Art. 6(1) product do **not** yet apply under the amended text (from 2028-08-02), although
  the original text set 2027-08-02 ([`docs/asof/`](docs/asof/)). Cellar's own
  "entry into force" metadata still lists the pre-omnibus date, which is why dates come from
  the legal text, not metadata. Gap reports can be produced as of a date
  (`--as-of`): on 2026-06-01 the post-market evidence was still current.
- **Document versions.** `product diff-docs` matches sections by heading and shows the
  evidence impact: risk management file v1.1 dropped the post-market section and with it the
  evidence for three requirements.
- **Overlaps.** 160 candidate pairs judged into 6 equivalent, 11 overlapping and 87 related
  links; on hand-written gold pairs 10/11 overlaps found (the miss was never retrieved), with
  the caveat that the 4 gold negatives never reached the judge
  ([`evals/results/`](evals/results/)). Overlaps enable evidence reuse queries.
- **What if the intended purpose changes.** A second assessment takes the intended purpose
  from the IFU. Citing MDR Art. 2(12) (the IFU is part of the intended purpose) and the stored
  text of Rule 11 (Annex VIII §6.3), it derives class IIa *or higher* depending on an
  unassessed severity, where the baseline relied on the manufacturer's own class
  ([`reports/what_if_ASM-DA-001_vs_ASM-DA-002.md`](reports/what_if_ASM-DA-001_vs_ASM-DA-002.md)).
- **Review.** `product review-links` accepts or rejects proposed evidence, contradiction and
  overlap links with reviewer, time and note.

Queries with their output: [`docs/phase3_example_queries.md`](docs/phase3_example_queries.md).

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
uv run cgraph law versions -r ai_act   # version diff + linking (needs the OJ text parsed)
uv run cgraph law rules && uv run cgraph law asof --date 2027-09-01
uv run cgraph product overlaps --provider anthropic && uv run cgraph product eval-overlaps
uv run cgraph product compare ASM-DA-001 ASM-DA-002
uv run cgraph product review-links --kind evidence
uv run cgraph agent ask "Which provision requires a stop button?" --provider anthropic
uv run cgraph agent tool applicability '{"on": "2027-09-01"}'
uv run cgraph agent eval --provider anthropic
uv run cgraph mcp                      # MCP server over stdio (see docs/mcp.md)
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
