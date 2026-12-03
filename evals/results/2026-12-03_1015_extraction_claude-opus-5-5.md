# Requirement extraction eval

> Research prototype, not legal or regulatory advice. Gold requirements are one annotator's reading of the provisions.

## Setup

- **AI Act**: run `20261203T101425Z-ai_act-632afe`, claude-code-agent:`claude-opus-5-5`, prompt `extract-v1` (`632afed0d76655e6`), text `02024R1689-20260727`, code `1225127-dirty`
- **MDR**: run `20261203T101339Z-mdr-632afe`, claude-code-agent:`claude-opus-5-5`, prompt `extract-v1` (`632afed0d76655e6`), text `02017R0745-20261109`, code `1225127-dirty`
- Gold set: version 1, status **reviewed**, annotator: Claude (claude-opus-5-5, drafted from the consolidated texts), reviewed by project owner (approved as drafted, 2026-12-03)
- Matching: `intfloat/multilingual-e5-base` cosine similarity, optimal one-to-one assignment per provision, threshold **τ = 0.950** (chosen on 24 positive / 24 negative hand-labelled pairs: F1 0.88; lowest positive 0.926, highest negative 0.946)
- Report generated at code `794f9fb`

> **Independence caveat.** The predictions come from the same model family that drafted the gold set (Claude), following the same written guidelines. The extracting agents never saw the gold set, but shared conventions make agreement (especially on statement wording, which the semantic matcher scores) higher than an independent model or annotator would reach. Read these numbers as a check of the pipeline and of guideline consistency, not as an independent accuracy estimate.

## Results

| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | Verbatim (final) | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AI Act | 6 | 28 | 27 | 27 | 100.0% | 96.4% | 98.2% | 100.0% | 100.0% | 100.0% | 0.87 | 100.0% | 100.0% | 0 |
| MDR | 6 | 27 | 27 | 27 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 0.90 | 100.0% | 100.0% | 0 |
| **All** | 12 | 55 | 54 | 54 | 100.0% | 98.2% | 99.1% | 100.0% | 100.0% | 100.0% | 0.88 | 100.0% | 100.0% | 0 |

**Robustness check: quote-overlap matching** (a prediction matches a gold requirement when their verbatim quote spans overlap with IoU >= 0.5; same one-to-one assignment):

| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | Verbatim (final) | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AI Act | 6 | 28 | 27 | 25 | 92.6% | 89.3% | 90.9% | 100.0% | 100.0% | 100.0% | 0.91 | 100.0% | 100.0% | 0 |
| MDR | 6 | 27 | 27 | 24 | 88.9% | 88.9% | 88.9% | 100.0% | 100.0% | 100.0% | 0.96 | 100.0% | 100.0% | 0 |
| **All** | 12 | 55 | 54 | 49 | 90.7% | 89.1% | 89.9% | 100.0% | 100.0% | 100.0% | 0.93 | 100.0% | 100.0% | 0 |

Precision and recall count requirements matched one-to-one. Actor, actor-explicit and modality accuracy, and quote IoU (character overlap of the predicted and gold quote spans) are measured on matched pairs only. *Verbatim (1st try)* is the share of quotes in the model's first answer that occur verbatim in the provision; non-verbatim answers are retried with the error, so *final* is 100% by construction unless a unit failed.

## Per provision

| Provision | Gold | Pred | Matched (semantic) | Matched (quote) | Actor | Modality | Calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| AI Act Art. 9(2) | 5 | 5 | 5 | 5 | 5/5 | 5/5 | 1 |
| AI Act Art. 9(5) | 5 | 5 | 5 | 5 | 5/5 | 5/5 | 1 |
| AI Act Art. 11(1) | 8 | 7 | 7 | 6 | 7/7 | 7/7 | 1 |
| AI Act Art. 12(2) | 3 | 3 | 3 | 3 | 3/3 | 3/3 | 1 |
| AI Act Art. 13(1) | 2 | 2 | 2 | 2 | 2/2 | 2/2 | 1 |
| AI Act Art. 14(4) | 5 | 5 | 5 | 4 | 5/5 | 5/5 | 1 |
| MDR Annex I §1 | 4 | 4 | 4 | 3 | 4/4 | 4/4 | 1 |
| MDR Annex I §3 | 8 | 8 | 8 | 6 | 8/8 | 8/8 | 1 |
| MDR Annex I §4 | 6 | 6 | 6 | 6 | 6/6 | 6/6 | 1 |
| MDR Annex I §17.2 | 1 | 1 | 1 | 1 | 1/1 | 1/1 | 1 |
| MDR Annex I §17.4 | 1 | 1 | 1 | 1 | 1/1 | 1/1 | 1 |
| MDR Annex II §4 | 7 | 7 | 7 | 7 | 7/7 | 7/7 | 1 |

## Errors (semantic matcher)

**AI Act Art. 11(1)**

- missed (best sim 0.866): The provider shall keep the technical documentation up to date.

