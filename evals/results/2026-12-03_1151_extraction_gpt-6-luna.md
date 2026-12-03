# Requirement extraction eval

> Research prototype, not legal or regulatory advice. Gold requirements are one annotator's reading of the provisions.

## Setup

- **AI Act**: run `20261203T114838Z-ai_act-632afe-2a9115`, openai:`gpt-6-luna`, prompt `extract-v1` (`632afed0d76655e6`), text `02024R1689-20260727`, code `91e8ff2`
- **MDR**: run `20261203T114953Z-mdr-632afe-f43de8`, openai:`gpt-6-luna`, prompt `extract-v1` (`632afed0d76655e6`), text `02017R0745-20261109`, code `91e8ff2`
- Gold set: version 1, status **reviewed**, annotator: Claude (claude-opus-5-5, drafted from the consolidated texts), reviewed by project owner (approved as drafted, 2026-12-03)
- Matching: `intfloat/multilingual-e5-base` cosine similarity, optimal one-to-one assignment per provision, threshold **τ = 0.950** (chosen on 24 positive / 24 negative hand-labelled pairs: F1 0.88; lowest positive 0.926, highest negative 0.946)
- Report generated at code `91e8ff2`

## Results

| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | Verbatim (final) | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AI Act | 6 | 28 | 28 | 24 | 85.7% | 85.7% | 85.7% | 91.7% | 100.0% | 100.0% | 0.80 | 78.6% | 100.0% | 0 |
| MDR | 6 | 27 | 27 | 25 | 92.6% | 92.6% | 92.6% | 100.0% | 96.0% | 100.0% | 0.88 | 88.9% | 100.0% | 0 |
| **All** | 12 | 55 | 55 | 49 | 89.1% | 89.1% | 89.1% | 95.9% | 98.0% | 100.0% | 0.84 | 83.6% | 100.0% | 0 |

**Robustness check: quote-overlap matching** (a prediction matches a gold requirement when their verbatim quote spans overlap with IoU >= 0.5; same one-to-one assignment):

| Regulation | Provisions | Gold | Predicted | Matched | Precision | Recall | F1 | Actor acc. | Actor-explicit acc. | Modality acc. | Quote IoU | Verbatim (1st try) | Verbatim (final) | Failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AI Act | 6 | 28 | 28 | 23 | 82.1% | 82.1% | 82.1% | 95.7% | 100.0% | 100.0% | 0.88 | 78.6% | 100.0% | 0 |
| MDR | 6 | 27 | 27 | 24 | 88.9% | 88.9% | 88.9% | 100.0% | 95.8% | 100.0% | 0.94 | 88.9% | 100.0% | 0 |
| **All** | 12 | 55 | 55 | 47 | 85.5% | 85.5% | 85.5% | 97.9% | 97.9% | 100.0% | 0.91 | 83.6% | 100.0% | 0 |

Precision and recall count requirements matched one-to-one. Actor, actor-explicit and modality accuracy, and quote IoU (character overlap of the predicted and gold quote spans) are measured on matched pairs only. *Verbatim (1st try)* is the share of quotes in the model's first answer that occur verbatim in the provision; non-verbatim answers are retried with the error, so *final* is 100% by construction unless a unit failed.

## Per provision

| Provision | Gold | Pred | Matched (semantic) | Matched (quote) | Actor | Modality | Calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| AI Act Art. 9(2) | 5 | 5 | 4 | 4 | 4/4 | 4/4 | 1 |
| AI Act Art. 9(5) | 5 | 5 | 5 | 5 | 5/5 | 5/5 | 2 |
| AI Act Art. 11(1) | 8 | 8 | 6 | 7 | 4/6 | 6/6 | 1 |
| AI Act Art. 12(2) | 3 | 3 | 3 | 1 | 3/3 | 3/3 | 1 |
| AI Act Art. 13(1) | 2 | 2 | 2 | 2 | 2/2 | 2/2 | 1 |
| AI Act Art. 14(4) | 5 | 5 | 4 | 4 | 4/4 | 4/4 | 2 |
| MDR Annex I §1 | 4 | 4 | 4 | 3 | 4/4 | 4/4 | 1 |
| MDR Annex I §3 | 8 | 8 | 8 | 6 | 8/8 | 8/8 | 1 |
| MDR Annex I §4 | 6 | 6 | 6 | 6 | 6/6 | 6/6 | 1 |
| MDR Annex I §17.2 | 1 | 1 | 1 | 1 | 1/1 | 1/1 | 1 |
| MDR Annex I §17.4 | 1 | 1 | 1 | 1 | 1/1 | 1/1 | 1 |
| MDR Annex II §4 | 7 | 7 | 5 | 7 | 5/5 | 5/5 | 2 |

## Errors (semantic matcher)

**AI Act Art. 9(2)**

- missed (best sim 0.899): The provider shall plan and run the risk management system as a continuous iterative process throughout the e…
- unmatched prediction (best sim 0.899): The provider shall ensure that the risk management system is regularly and systematically reviewed and update…

**AI Act Art. 11(1)**

- missed (best sim 0.929): The provider shall keep the technical documentation up to date.
- missed (best sim 0.920): Notified bodies shall accept the simplified technical documentation form for the purposes of the conformity a…
- unmatched prediction (best sim 0.929): The provider shall keep the technical documentation of a high-risk AI system up to date.
- unmatched prediction (best sim 0.920): A notified body shall accept the form for the purposes of the conformity assessment.
- attribute mismatch: A provider that is an SME, including a start-up, or an SMC may provide the elem… (actor ok: False, modality ok: True)
- attribute mismatch: A provider that is an SME, start-up or SMC and opts to provide the Annex IV inf… (actor ok: False, modality ok: True)

**AI Act Art. 14(4)**

- missed (best sim 0.942): The provider shall provide the high-risk AI system in such a way that the persons assigned human oversight ca…
- unmatched prediction (best sim 0.962): The provider shall provide the high-risk AI system to the deployer in such a way that natural persons to whom…

**MDR Annex II §4**

- missed (best sim 0.944): The demonstration of conformity shall include the harmonised standards, common specifications or other soluti…
- missed (best sim 0.949): The information on controlled documents shall include a cross-reference to the location of the evidence withi…
- unmatched prediction (best sim 0.944): The manufacturer shall ensure that the demonstration of conformity identifies the harmonised standards, CS or…
- unmatched prediction (best sim 0.949): The manufacturer shall ensure that the information referred to under point (d) incorporates a cross-reference…

