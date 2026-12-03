---
synthetic: true
product: Doku-Assistent
doc_key: DA-IFU-001
title: Instructions for Use
doc_type: instructions_for_use
version: 1.0
valid_from: 2026-03-15
---

## 1. Manufacturer and contact

Doku-Assistent Demo GmbH (fictitious), Musterstraße 1, 10115 Berlin, Germany.
Support: support@doku-assistent.example. No authorised representative is required because the
manufacturer is established in the Union.

## 2. What Doku-Assistent does

Doku-Assistent listens to the conversation between clinician and patient, produces a
transcript and turns it into a structured draft note. Based on the documented findings, the
software suggests the most likely diagnoses together with ICD-10-GM codes, so that the
treating physician can use these suggestions when deciding on the further treatment of the
patient.

## 3. Performance and limitations

On the manufacturer's synthetic test set, the speech recognition reaches a word error rate of
about 9 % and the structured notes contain 94 % of the clinically relevant statements of the
conversation. Accuracy decreases with background noise, strong dialects, overlapping speech and
rare drug names. Medication names and dosages must always be checked against the transcript.

## 4. How to review a draft

Each statement in the draft note is linked to the part of the transcript it is based on.
Statements the grounding check could not confirm are highlighted in orange. Review every
statement, correct or delete wrong ones, and confirm the ICD-10-GM codes one by one. A draft
cannot be stored before the clinician has approved it with their personal login.

## 5. Known risks for users

Do not rely on the draft without reading it: the software can omit statements, attribute them
to the wrong speaker or misrecognise numbers. The highlighted grounding warnings reduce but do
not remove this risk.

## 6. Technical requirements

Doku-Assistent runs in the hospital's own IT environment. Please contact your IT department
for questions about installation.
