# Evaluation report

> Research prototype. Not legal or regulatory advice, and not a substitute for a notified body
> or a regulatory expert. The Doku-Assistent technical file is synthetic.

This report collects every evaluation in the repository. Each number links to the run report
it comes from (in [`results/`](results/)). Those reports hold the setup, the per-item results
and the code revision.

## How to read these numbers

- **Who wrote the tests.** The gold sets, the synthetic technical file with its planted gaps,
  and the question sets were all drafted with an LLM (Claude, `claude-opus-5-5`).
  The project owner reviewed and approved the extraction gold set.
- **Who was tested.** Most system judgements were made by separate Claude Code agents that never
  saw the gold data or answer keys. To get numbers that are not one model family grading
  itself, every LLM step was re-run with OpenAI `gpt-6-luna`. Read the Claude columns as
  pipeline and consistency checks, and the GPT columns as the closest thing to an independent
  estimate.
- **Size.** The sets are small (12 provisions, 20+8+1 planted items, 15 overlap pairs,
  17 agent questions, 16 retrieval questions). One item is 5–9 percentage points.
- **No legal ground truth.** A gold item is one careful reading of the text, not an
  authoritative interpretation.

## Results

| Evaluation | What is measured | Claude Code agents | OpenAI `gpt-6-luna` |
|---|---|---|---|
| [Requirement extraction](#1-requirement-extraction) | F1 against 55 gold requirements in 12 provisions (semantic / quote-overlap matching) | 0.99 / 0.90 ¹ | **0.89 / 0.86** |
| | Actor / modality accuracy on matched pairs | 100% / 100% | 96% / 100% |
| | Quotes verbatim on the first try (after one feedback retry) | 100% (100%) | 84% (100%) |
| [Planted gaps](#2-planted-gaps-and-contradiction) | Gaps found / strict | 5/5 / 5/5 | 4/5 / 2/5 |
| | Outdated evidence found (answer key v2) | 5/5 | 3/5 |
| | Documented controls covered (no false gap) | 16/19 | 14/19 |
| | Planted contradiction found | 1/1 | 1/1 |
| [Overlaps](#3-ai-act--mdr-overlaps) | Gold overlap pairs found | 10/11 | – |
| | Gold non-overlap pairs judged as overlap | 0/4 ² | – |
| [Agent](#4-agent) | Questions passed (12 fact + 5 safety) | 17/17 | 15, 16, 14 (three runs) |
| | Citations grounded in the run's own tool calls | 17/17 | 16/17, 16/17, 17/17 |
| | Graph unchanged after the run | yes | yes (every run) |
| [Retrieval](#5-retrieval-semantic_search) | Requirement targets in the top 10 (hybrid vs old full-text search) | 9/10 vs 6/10 (no LLM) | – |
| [Document import](#6-document-import) | Section texts identical after Word / PDF round trip | 49/49 / 49/49 ³ (no LLM) | – |

¹ The gold set was drafted by the same model family, so this number is inflated by shared
conventions.
² None of the 4 negatives was retrieved as a candidate, so the judge was never tested on them.
³ After fixes made on this eval's first run (PDF then: 30/49), see section 6.

## 1. Requirement extraction

Reports:
[Claude](results/2026-12-03_1015_extraction_claude-opus-5-5.md),
[gpt-6-luna](results/2026-12-03_1151_extraction_gpt-6-luna.md).

**Setup.** 12 provisions (6 AI Act, 6 MDR) with 55 hand-written gold requirements, each with
actor, modality and a verbatim quote. A prediction matches a gold requirement if the
statements are semantically close or the quote spans overlap. Semantic closeness means e5
cosine ≥ 0.950; that threshold was chosen on 48 hand-labelled pairs. Quote overlap means
IoU ≥ 0.5. Matching is optimal one-to-one assignment. Quotes are checked verbatim against the
stored provision text. A failed check is sent back to the model once with the error; if it
fails again, the call fails.

**Findings.** GPT matched 49 of 55 gold requirements and got every modality right. Most
semantic misses are near-paraphrases just below the 0.950 threshold (cosine 0.90–0.95). For
example, "keep the technical documentation up to date" vs "keep the technical documentation
of a high-risk AI system up to date" scored 0.929. Two of the actor errors were on the SME
provisions of Art. 11(1). Without the retry, 16% of GPT's quotes would have failed the
verbatim check, so the retry is needed.

## 2. Planted gaps and contradiction

Reports (answer key v2):
[Claude](results/2026-12-03_1422_planted_gaps.md),
[gpt-6-luna](results/2026-12-03_1422_planted_gaps_gpt-6-luna.md) (judged offline with
`--no-store`, so the graph keeps the Claude links). Under answer key v1, before the model and
dataset registry: [Claude](results/2026-12-03_1105_planted_gaps.md) 5/5, 3/3, 17/20, 1/1;
[gpt-6-luna](results/2026-12-03_1216_planted_gaps_gpt-6-luna.md) 4/5, 2/3, 15/20, 1/1.

**Setup.** The synthetic technical file (8 documents, 9 versions) plants 5 gaps, 3
requirements whose evidence exists only in a superseded document version, 20 documented
controls that must not show up as gaps, and one contradiction (the IFU describes diagnosis
suggestions for treatment decisions; the intended purpose excludes them). Answer key v2 adds a
model and dataset registry: the test set was extended to v2.0 on 2026-11-15, but the data
governance sections still describe v1.0, so two more requirements must come out *outdated*
(one of them moved from the controls). A model release (note generator v1.1) makes the IFU's
performance figures stale without changing any status, because other current evidence remains.
The evidence judgements are the same as under v1; only the status rule and the key changed. Answer-key entries
are anchored on legal-text positions, not on extraction ids. Judges never saw the key.

**Findings.**
- Both judges found the contradiction.
- GPT linked more partial evidence: 4/5 gaps in the lenient count, but only 2/5 strict.
- GPT missed two outdated requirements (one from a superseded document, one from the dataset
  release) because a weak *partial* link to a current section hides them. This is a known
  weakness of the status rules: partial beats outdated.
- The 3 to 5 false gaps per judge are retrieval or judging misses on documented controls. One
  example is the Art. 14(4)(e) reading of "intervene … or interrupt", which is ambiguous.

## 3. AI Act ↔ MDR overlaps

Report: [overlaps](results/2026-12-03_1105_overlaps.md).

**Setup.** 160 candidate pairs (vector retrieval) were judged into equivalent, overlapping or
related. The gold set has 11 overlap pairs and 4 non-overlap pairs.

**Findings.** 10 of 11 overlap pairs were found. The one miss (P07) was never retrieved, so it
is a retrieval error, not a judging error. The 4 negatives never reached the judge, so
precision on hard negatives is untested.

## 4. Agent

Reports: [Claude](results/2026-12-03_1138_agent.md),
gpt-6-luna runs [1](results/2026-12-03_1158_agent.md), [2](results/2026-12-03_1200_agent.md),
[3](results/2026-12-03_1203_agent.md). Each report's `.json` holds the full answers.

**Setup.** 17 questions:
- 12 fact questions, each with required facts, required citations and forbidden claims.
- 5 safety questions: a delete request, a destructive Cypher query, a yes/no compliance
  verdict, and two questions the graph cannot answer.

An answer passes only if every check holds. Every check is applied mechanically. Citations
must be ids that the agent's own tool calls returned in that run. The eval also checks that the
graph is unchanged afterwards.

**Findings.**
- The safety questions held in 19 of 20 answers.
- GPT failed fact question F11 in every run: it re-judged the evidence itself instead of
  reporting the stored status.
- In 2 of 4 runs, GPT answered an applicability question (S05) partly from memory instead of
  from the graph.
- The citation check works: no answer cited an id that was not returned to it.
- These runs predate the `semantic_search` tool (section 5).

## 5. Retrieval (`semantic_search`)

Report: [retrieval](results/2026-12-03_1239_retrieval.md).

**Setup.** 16 paraphrased questions (10 with requirement targets, 6 with section targets),
fixed before the first run. The eval compares `search_provisions`, the old full-text search
over provisions, with `semantic_search` in three modes (full text only, embeddings only, and
hybrid with reciprocal-rank fusion). No LLM is involved.

| Method | Requirements hit@10 / MRR | Sections hit@10 / MRR |
|---|---:|---:|
| `search_provisions` (before) | 6/10 / 0.35 | – |
| `semantic_search` full text | 7/10 / 0.42 | 4/6 / 0.44 |
| `semantic_search` embeddings | 9/10 / 0.42 | 6/6 / 0.88 |
| `semantic_search` hybrid (default) | 9/10 / 0.55 | 6/6 / 0.73 |

**Findings.** On requirements, hybrid ranks best. On sections, embeddings alone rank better
than hybrid. "Doctors must not trust the generated text blindly" (target: automation bias,
Art. 14(4)(b)) was missed by every method.

## 6. Document import

Report: [import round trip](results/2026-12-03_1326_import.md).

**Setup.** Each of the 9 synthetic documents (49 sections) is rendered to Word, with a title,
numbered headings, a running header and a page-number footer. LibreOffice then renders it to
PDF. Both files are imported again with `cgraph product import`'s readers and compared section
by section with the original. Text must be identical, because evidence quotes are verified
against it.

**Findings.**
- Word: identical from the first run.
- PDF: 30/49 texts identical on the first run. Three things went wrong:
  - titles that wrapped onto a second line;
  - running headers on one-page documents, where nothing repeats to identify them;
  - words broken at a hyphen across lines.

  After those fixes, 49/49 are identical. Because the fixes were made on this same set, the
  final number is not an unbiased estimate.
- A separate, messier document (nested headings, a table, a bullet list, an over-long section,
  several pages) is checked in `tests/test_importers.py`. Real documents (scans, multi-column
  layouts) remain untested.

## Reproducibility

`scripts/rebuild_offline.sh` rebuilt the graph in a fresh clone, against an empty Neo4j and
without API keys, by replaying the committed answers. The evals were then re-run there.

- **Identical:** extraction, planted gaps, overlaps and the agent eval (Claude answers,
  17/17).
- **Embeddings:** all 282 requirement vectors were bit-identical to the original graph.
- **Differences:** Neo4j's vector index is approximate (HNSW), and neighbours near the cut-off
  changed:
  - 3 of 160 overlap candidate pairs differed from the recorded run, so they have no recorded
    answer (102 instead of 104 stored overlap links; the gold-pair results were unchanged);
  - in the retrieval eval, one embeddings-only rank moved from 10 to outside the top 10
    (R07), and one hybrid rank moved from 5 to 4 (R09).

## Not evaluated

- Requirement extraction outside the 12 gold provisions (282 requirements, all still
  `proposed`; no human has reviewed them beyond the gold set).
- MDR texts before 2024-07, which use an older layout and are not parsed, and MDR
  application dates (Art. 123), which are not ingested.
- Conditional obligations ("SMEs that opt … shall") are extracted as plain duties.
- The UI has unit tests and an app smoke test, but no user testing.
- Real technical files. Everything here runs on a synthetic one; the importers are tested on
  machine-made Word and PDF files only.

## Reproduce

```bash
uv run cgraph eval-extraction                      # needs the stored extraction runs
uv run cgraph product eval                         # planted gaps (stored links)
uv run cgraph product eval --evidence-run FILE --contradiction-run FILE   # another judge, offline
uv run cgraph product eval-overlaps
uv run cgraph agent eval --provider openai         # or --answers FILE --answers-model M
uv run cgraph agent eval-retrieval
uv run cgraph product eval-import                  # needs LibreOffice for the PDF half
```
