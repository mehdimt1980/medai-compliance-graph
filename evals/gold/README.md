# Extraction gold set

`requirements.json` holds hand-written requirements for 12 provisions (6 AI Act, 6 MDR), used
by `cgraph eval-extraction`. **Status: reviewed.** It was drafted by Claude from the ingested
consolidated texts and approved by the project owner without changes (2026-12-03). It is one
reading of the provisions by one drafter and one reviewer, not legal ground truth; the
judgment calls are listed under "Annotation guidelines".

Texts: AI Act consolidated version `02024R1689-20260727` (includes Regulation (EU) 2026/1744,
the Digital Omnibus on AI) and MDR consolidated version `02017R0745-20261109`.
`tests/test_evaluation.py` checks that every gold quote occurs verbatim in those texts.

## Provisions and why they were chosen

| Regulation | Provision | Why |
|---|---|---|
| AI Act | Art. 9(2) | Lifecycle statement + lettered steps; implicit actor |
| AI Act | Art. 9(5) | Flat layout: paragraph text, points and a closing subparagraph |
| AI Act | Art. 11(1) | Amended by 2026/1744; four actors (provider, SMEs, Commission, notified bodies); a `may` |
| AI Act | Art. 12(2) | Points that complete an introductory sentence |
| AI Act | Art. 13(1) | Two passive requirements in one paragraph |
| AI Act | Art. 14(4) | Five enabling points under one obligation |
| MDR | Annex I §1 | Several duties in two sentences, one `shall not` with a proviso |
| MDR | Annex I §3 | Explicit actor in the list intro; six points |
| MDR | Annex I §4 | Ordered priorities; explicit actor |
| MDR | Annex I §17.2 | Single software-lifecycle requirement |
| MDR | Annex I §17.4 | Single explicit requirement |
| MDR | Annex II §4 | Documentation contents; implicit actor; trailing sentence inside point (d) |

## Annotation guidelines

These are the same rules the extraction prompt states (`src/compliance_graph/prompts/`).

1. **What counts:** obligations (`shall`), prohibitions (`shall_not`), recommendations
   (`should`) and permissions (`may`) that a party must or can act on. Definitions, purpose
   statements and Commission empowerments to adopt delegated acts are not requirements.
2. **Atomicity:** one requirement per independently checkable duty. Each lettered point that
   names something to do or contain is its own requirement. A verb series about one object
   stays together ("establish, implement, document and maintain a risk management system").
   Conditions and provisos stay inside the requirement they limit.
3. **"Shall be understood as" sentences** that describe how a process must be run (e.g. "a
   continuous iterative process … requiring regular systematic review and updating") count as
   a requirement on how that process is run.
4. **Actor:** the party obliged. Passive requirements on the product or its documentation
   ("High-risk AI systems shall …", "Devices shall …", "The documentation shall contain …")
   are attributed to the provider (AI Act) or manufacturer (MDR) with `actor_explicit: false`.
   This attribution is not from memory: it rests on AI Act Art. 16, point (a) and MDR
   Art. 10(1), which are ingested and linked from each such requirement (`ACTOR_BASIS`).
   `actor_explicit: true` when the provision names the party, including only in the
   introductory words of a list ("manufacturers shall: (a) …"). SMEs/SMCs are recorded as
   `provider` (providers of a given size).
5. **Quote:** the shortest contiguous verbatim span that grounds the requirement, copied
   exactly (typographic quotes included), never from the context, and never shared by two
   requirements.

## Matching and its limits

A predicted requirement matches a gold one if their statements' cosine similarity under
`intfloat/multilingual-e5-base` is at least τ. An optimal one-to-one assignment per
provision then maximises total similarity among eligible pairs. τ is chosen on
`matching_calibration.json`: 24 positive pairs (same requirement, reworded) and 24 negative
pairs (different requirements, mostly from the same provision). The chosen value is stored
in `matching_threshold.json`.

Calibration result: **τ = 0.950**, F1 0.88 (precision 1.00, recall 0.79) on the pairs. The
score ranges overlap. The lowest positive (0.926) is an active/passive rewording. The highest
negative (0.946) is two different points of the same paragraph, which share most of their
words. So the semantic matcher is strict: it rarely credits a wrong match but misses some
correct ones, so **semantic precision and recall are lower bounds**.

As a robustness check, the report also scores a deterministic **quote-overlap matcher**: a
prediction matches a gold requirement when their quote spans overlap with IoU ≥ 0.5. It is
independent of wording, but penalises a model that quotes a much longer or shorter span than
the gold. The truth is expected to lie between the two; a large gap marks provisions to
inspect by hand.
