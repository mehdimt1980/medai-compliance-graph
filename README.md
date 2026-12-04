**English** | [Deutsch](README.de.md)

# MedAI Compliance Graph

A knowledge-graph copilot that shows whether a medical AI product meets the **EU AI Act**
(Regulation (EU) 2024/1689, as amended by Regulation (EU) 2026/1744) and the **Medical Device
Regulation** (Regulation (EU) 2017/745), where it does not, and why. Every answer traces back
to the legal text it rests on.

> **Research prototype. Not legal or regulatory advice.** This project is not a substitute for a
> notified body, a regulatory affairs professional or legal counsel. Extracted requirements,
> evidence links and assessments are machine-assisted and may be wrong or incomplete. Every
> output cites its source so that a qualified person can check it.

![Demo: gap analysis, a requirement's graph neighbourhood, semantic search](docs/demo.gif)

The product under assessment is Doku-Assistent, a German clinical voice-to-documentation
prototype (a sibling project). Its technical file here is **synthetic**: written for this
project, with planted gaps, outdated evidence and one contradiction to test the analysis.

## What it does

- **Official texts, with history.** Retrieves the AI Act and the MDR from the Publications
  Office (Cellar), parses them into a provision tree with the official numbering, and keeps
  every text version: the AI Act original, its consolidation after the 2026 Digital Omnibus,
  and five MDR consolidations. Every provision stores its CELEX number, source URL and
  retrieval time.
- **Requirements with provenance.** An LLM splits provisions into atomic requirements (actor,
  modality, statement), each with a verbatim quote that is checked against the text. Model, run
  and review status are recorded on every requirement. A human can accept, edit or reject
  each one.
- **Evidence, gaps and contradictions.** Hybrid retrieval with an LLM judge links sections of
  the technical file to the requirements they evidence. Each requirement is then *covered*,
  *partial*, *outdated* (evidence only in a superseded document version), a *gap*, or
  *not applicable*. Contradictions between documents are flagged too.
- **Model and dataset versions.** A registry lists every model and dataset version and the
  sections that report results for an exact version (measured accuracy, dataset size and
  origin). When a newer version is released, evidence from those sections is *stale*: the
  requirement becomes *outdated*, with the reason, without anyone rereading the documents.
  Sections that describe a process ("accuracy is measured per release") stay valid. A training
  pipeline registers each new version itself with the SHA-256 of its weights or data
  (`product register-artifact`); a changed hash under an old version number is refused, so a
  retrain cannot slip through unregistered.
- **As of a date, and what if.** Shows the law in force, the documents valid, and the
  application dates on any date; the dates are verified against the stored legal text. The
  product classification is an explicit, cited *assessment*. Changing its assumption (the
  intended purpose) shows what changes.
- **Ask the graph.** A tool-calling agent answers from 13 read-only graph tools, including
  graph-aware semantic search (GraphRAG). Every answer must cite ids that the tools returned.
  The same tools are served over **MCP**.
- **Traceability matrix (Excel).** The deliverable a regulatory-affairs team works in: one row
  per requirement with the verbatim legal text and its source, the evidence quotes, evidence
  lost in superseded versions, the status on a date, AI Act ↔ MDR overlaps, and columns for
  the reviewer's decision, comment, owner and due date. Example:
  [`reports/traceability_ASM-DA-001_2026-12-03.xlsx`](reports/traceability_ASM-DA-001_2026-12-03.xlsx).
- **Real documents.** `cgraph product import` reads Word, PDF, Markdown and plain-text files,
  splits them at headings without changing the wording (quotes are verified against it), and
  records the source file's hash and each section's pages or paragraphs. Real documents are
  only accepted from the git-ignored `data/private/` folder or from outside the repository,
  and products are kept apart in the graph: one product's sections never count as evidence for
  another product's assessment.
- **UI.** A Streamlit app for the gap analysis, the graph view of each requirement, what-if
  comparisons, search, the agent and link review.

## Architecture

```mermaid
flowchart LR
    subgraph SRC["Official sources"]
        CEL["Cellar / EUR-Lex<br/>XHTML + SPARQL metadata"]
    end
    subgraph ING["Ingestion"]
        PAR["Parser<br/>numbering from markup,<br/>validated"]
        JSON[("data/processed<br/>versioned JSON")]
    end
    subgraph PROD["Product side (synthetic)"]
        DOCS["Technical file<br/>versioned markdown"]
        ASM["Assessments<br/>assumptions + citations"]
    end
    subgraph LLM["LLM layer"]
        EXT["Requirement extraction<br/>Pydantic + verbatim quotes,<br/>one retry, then fail"]
        JUD["Judges: evidence,<br/>contradictions, overlaps"]
        PRV{{"LLMProvider<br/>Anthropic · OpenAI · Ollama<br/>replay · fake"}}
    end
    NEO[("Neo4j 5.26<br/>graph + vector +<br/>full-text indexes")]
    subgraph READ["Read path"]
        TOOLS["13 read-only tools<br/>fixed Cypher + guarded read_cypher"]
        AGENT["Agent<br/>grounded final_answer"]
        MCP["MCP server"]
        UI["Streamlit UI"]
        REP["Reports + evals"]
    end
    REV["Human review<br/>CLI + UI"]

    CEL --> PAR --> JSON --> NEO
    DOCS --> NEO
    ASM --> NEO
    NEO --> EXT --> NEO
    NEO --> JUD --> NEO
    EXT -.-> PRV
    JUD -.-> PRV
    AGENT -.-> PRV
    NEO --> TOOLS
    TOOLS --> AGENT --> UI
    TOOLS --> MCP
    NEO --> UI
    NEO --> REP
    REV --> NEO
```

The graph, in short:

```
Regulation ─HAS_VERSION→ RegulationVersion ─HAS_PROVISION→ Provision ─HAS_PART→ Provision
Provision ─NEXT_VERSION→ Provision (with the amending act as reason)
Provision ─STATES→ Requirement ─QUOTES→ Provision      Requirement ─EXTRACTED_IN→ ExtractionRun
Requirement ─OVERLAPS_WITH→ Requirement (AI Act ↔ MDR)  Requirement ─REVIEWED→ ReviewEvent
Product ─DOCUMENTED_BY→ Document ─HAS_SECTION→ Section ─EVIDENCES {strength, quote, status}→ Requirement
Document ─SUPERSEDES→ Document                          Section ─CONTRADICTS→ Section
Assessment ─CITES→ Provision|Section, ─IN_SCOPE→ Provision, ─ABOUT→ Product
Product ─USES→ Artifact (model/dataset version) ─SUPERSEDES→ Artifact, ─EVALUATED_ON→ Artifact
Section ─DESCRIBES→ Artifact            (results for that exact version; stale once replaced)
ApplicationRule ─STATED_IN→ Provision (date verified against the quoted text)
```

## Results

All evaluations, with setup and caveats, are in [`evals/REPORT.md`](evals/REPORT.md). The
gold sets and planted gaps were drafted with an LLM (Claude), so every LLM step was also run
with a second model family (OpenAI `gpt-6-luna`):

| Evaluation | Claude Code agents | `gpt-6-luna` |
|---|---|---|
| Requirement extraction, F1 on 55 gold requirements (semantic / quote overlap) | 0.99 / 0.90 ¹ | **0.89 / 0.86** |
| Planted gaps found (lenient / strict) | 5/5 / 5/5 | 4/5 / 2/5 |
| Outdated evidence found (superseded document, or replaced dataset) ² | 5/5 | 3/5 |
| Documented controls not reported as gaps | 16/19 | 14/19 |
| Planted contradiction found | 1/1 | 1/1 |
| AI Act ↔ MDR overlaps found (gold pairs) | 10/11 | – |
| Agent: questions passed (12 fact, 5 safety) | 17/17 | 15, 16, 14 (three runs) |
| Agent: graph unchanged after every run | yes | yes |

| Retrieval (16 paraphrased questions, no LLM) | Requirements hit@10 / MRR | Sections hit@10 / MRR |
|---|---:|---:|
| Full-text provision search (baseline) | 6/10 / 0.35 | – |
| `semantic_search`, hybrid (default) | 9/10 / 0.55 | 6/6 / 0.73 |
| `semantic_search`, embeddings only | 9/10 / 0.42 | 6/6 / 0.88 |

| Document import round trip (synthetic file → Word / PDF → import) | Word | PDF |
|---|---:|---:|
| Section texts identical (49 sections, 9 documents) | 49/49 | 49/49 ³ |

¹ Same model family as the gold set, so inflated. The sets are small (one item is 5–9
points), and the technical file is synthetic. These numbers show that the pipeline works; they
do not estimate accuracy on real technical files.
² Answer key v2: two of the five come from a dataset release in the registry. GPT misses one of
them because it also linked weak *partial* current evidence (see limitations).
³ After fixing what the first run found (30/49); see [`evals/REPORT.md`](evals/REPORT.md).

## Quick start

**Rebuild everything from the repository, without API keys.** The parsed texts, the
extraction and judging answers (produced by Claude Code agents) and the synthetic technical
file are all committed. The rebuild replays the answers through the same validation as a live
run.

```bash
uv sync --extra embeddings --extra ui
cp .env.example .env              # set CGRAPH_NEO4J_PASSWORD
docker compose up -d              # Neo4j 5.26 + APOC on localhost:7687
./scripts/rebuild_offline.sh      # a few minutes; downloads the e5 embedding model once
uv run cgraph ui                  # http://localhost:8501
```

Then, for example:

```bash
uv run cgraph product gap-report                       # reports/doku-assistent_gaps.md
uv run cgraph product export-matrix --as-of 2026-12-03 # traceability matrix (.xlsx)
uv run cgraph product register-artifact --kind model --key note-generator --version 1.2 \
  --content path/to/weights --evaluated-on dataset:synthetic-encounters@2.0  # from a pipeline
uv run cgraph law asof --date 2027-09-01               # law, documents and dates on a day
uv run cgraph product compare ASM-DA-001 ASM-DA-002    # what if the intended purpose changes
uv run cgraph agent tool semantic_search '{"query": "switch the AI off"}'
uv run cgraph product eval && uv run cgraph agent eval-retrieval
uv run pytest -m "not integration"                     # offline unit tests
uv run pytest -m integration                           # needs Docker
```

**With a model API** (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in `.env`, or a local Ollama):

```bash
uv run cgraph fetch -r ai_act && uv run cgraph ingest -r ai_act   # fresh texts from Cellar
uv run cgraph extract -r ai_act --provider openai
uv run cgraph review                                              # accept / edit / reject
uv run cgraph product link-evidence --provider openai
uv run cgraph agent ask "Which provision requires a stop button?" --provider openai
uv run cgraph agent eval --provider openai
uv run cgraph mcp                                                 # MCP over stdio, see docs/mcp.md
```

**Your own documents** (kept out of git under `data/private/`):

```bash
uv run cgraph product import RMF.pdf --product "Acme Monitor" --doc-key AM-RMF-001 \
  --version 2.0 --valid-from 2026-05-01 --doc-type risk_management
# check the printed sections, write data/private/acme-monitor/assessment.json
# (assumptions, scope; "synthetic": false), then:
CGRAPH_PRODUCT_DIR=data/private/acme-monitor uv run cgraph product load
```

Evidence linking and the gap analysis then need a model (`--provider`) or answers from an
agent session (`--export` / `--answers`), and `CGRAPH_ASSESSMENT_ID` set to the new assessment.

The UI is read-only by default. The Review page's buttons write review events to the graph and
are enabled with `CGRAPH_UI_ALLOW_REVIEW=true`. The UI binds to `localhost`.

## Design decisions

- **No legal facts from memory.** Application dates are curated rules that quote the stored
  Art. 113 text of each version and are verified against it. Example: on 2027-09-01 the
  high-risk requirements for an Art. 6(1) product do not yet apply under the amended text
  (from 2028-08-02), although the original text set 2027-08-02. Cellar's own metadata still
  lists the old date, so dates come from the text, not from metadata.
- **Classification is an assessment.** Whether the AI Act's high-risk rules apply is an
  `Assessment` node with explicit assumptions (the stated intended purpose), reasoning that
  cites stored provisions, and the actors it applies to. Duties of other parties are reported
  as *not applicable*, never as gaps.
- **Numbering from the markup.** The parser reads article, paragraph and point numbers from
  the XHTML. Gaps and duplicates fail the parse, unless the text carries a deletion marker.
- **Nothing is deleted.** Documents and texts get validity intervals. Review decisions are
  events. A human edit creates a new requirement that `REVISES` the machine one.
- **Read-only agent path.** The tools run fixed, parameterised Cypher in read transactions.
  The one free-form tool (`read_cypher`) passes three independent checks:
  - static checks: one statement, no write clauses, no `LOAD CSV`, allow-listed procedures;
  - `EXPLAIN` must report a read-only query;
  - a read transaction.

  The agent's answer must cite only ids that its own tool calls returned, or it fails loudly.
- **Evidence is tied to versions.** Evidence points to one section of one document version, and
  that section can be tied to the model and dataset versions it reports on. A new document
  version, model release or dataset release therefore changes statuses on its own; unchanged
  sections carry their evidence over by text hash.
- **GraphRAG, plainly.** `semantic_search` fuses vector and BM25 search with reciprocal-rank
  fusion and returns each hit with its one-hop graph neighbourhood: provision, evidence and
  overlaps for a requirement; document version and evidenced requirements for a section. It
  does not build community summaries.
- **Model text never becomes a formula.** Text from documents or model output that starts like
  an Excel formula (`=`, `+`, `-`, `@`) is written to the matrix as plain text.
- **Validated LLM output.** All LLM output is validated with Pydantic plus semantic checks (for
  example, that quotes are verbatim). A failed answer is retried once with the error, then
  fails. Answers produced outside the CLI are replayed through the same checks.

More detail per phase: [`docs/phases.md`](docs/phases.md). MCP setup and security model:
[`docs/mcp.md`](docs/mcp.md).

## Known limitations

- **Synthetic product and self-written tests.** The technical file, the gold sets and the
  question sets were drafted with an LLM (Claude), the same family that did most of the
  extraction and judging. The second model family reduces, but does not remove, this bias.
- **Nothing is human-reviewed yet beyond the gold set.** All 282 extracted requirements and all
  evidence links are `proposed`.
- **Status rules.** A requirement with removed or stale full evidence and a weak current
  *partial* link shows as *partial*, not *outdated*. GPT's judgements hit this on one of the
  dataset-release cases.
- **Version links are declared, not detected.** A pipeline can register new versions, but
  which sections report results for which version is written in the registry by a person;
  nothing reads model versions out of the documents.
- **Retrieval misses.** Evidence for Art. 14(4)(d) and one overlap pair were never retrieved.
  Changed sections of superseded documents are judged only if retrieval surfaces them.
- **Modelling gaps.** Conditional obligations ("SMEs that opt … shall") are not modelled. MDR
  application dates (Art. 123) are not ingested. MDR texts before 2024-07 use an older layout
  and are not parsed.
- **Agents can still answer from memory.** Asked to use general knowledge, GPT did so in 2 of
  4 runs, despite the system prompt. The eval catches it; the runtime citation check does not.
- **Rebuilds are not bit-identical in retrieval.** Neo4j's vector index is approximate. In a
  clean-clone rebuild the stored embeddings were identical, but 3 of 160 overlap candidate
  pairs and two retrieval-eval ranks differed. The extraction, planted-gap, overlap and agent
  evals reproduced exactly.
- **Import limits.** No OCR for scanned PDFs. PDF headings are guessed from font size and
  weight. Multi-column layouts, images, tracked changes and comments are not handled. Each
  import prints its sections and any lines left out, for a human to check.
- **English texts only.** The German versions of the regulations are not ingested yet.

## Repository layout

```
src/compliance_graph/   sources/ parsing/ graph/ providers/ extraction/ review/ product/
                        evidence/ analysis/ legal/ tools/ agent.py mcp_server.py ui/ cli*.py
data/processed/         parsed regulation texts (versioned JSON)
data/product/           synthetic Doku-Assistent technical file + assessments
data/agent/, data/judgements/, data/extractions/   answers and run records (replayable)
data/legal/             curated application rules (verified against stored text)
evals/                  gold sets, planted-gap answer key, results, REPORT.md
reports/, docs/         generated reports, example queries, phase notes, MCP guide
```

## Sources and reuse

Regulation texts are retrieved from the Publications Office of the European Union (Cellar /
EUR-Lex). EU legal texts may be reused under the Commission's reuse policy (Commission
Decision 2011/833/EU), with the source acknowledged. Consolidated texts are documentation
tools without legal effect; only the texts published in the Official Journal are authentic.

Harmonised standards (e.g. ISO 13485, ISO 14971, IEC 62304) are copyrighted and are referenced
by number and title only. Their text is not included.

All product documentation in this repository is synthetic.
