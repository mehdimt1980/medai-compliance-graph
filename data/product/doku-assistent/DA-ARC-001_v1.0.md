---
synthetic: true
product: Doku-Assistent
doc_key: DA-ARC-001
title: Software Architecture, Performance and Security
doc_type: architecture
version: 1.0
valid_from: 2026-02-20
---

## 1. Architecture overview

The pipeline has five components: speech recognition (local Whisper model), speaker
attribution, structured note generation by a language model, a grounding check that verifies
every statement against the transcript, and FHIR R4 export after clinician approval. All
components run in one container in the customer's environment.

## 2. Reliability and fault handling

The pipeline is deterministic for a given input and model version (temperature 0), so the same
recording yields the same draft. If any component fails or times out, the encounter is marked
as failed, no partial draft is shown, and the clinician is asked to document manually; a
failed language-model response is retried once and never stored without passing schema
validation.

## 3. Accuracy and robustness

Accuracy is measured per release on the synthetic test set (word error rate, note completeness,
ICD-10-GM code accuracy) and must not fall below the release thresholds in the verification
plan. Robustness is tested with background noise, dialect recordings and overlapping speech;
results are tracked across releases to ensure consistent performance.

## 4. Cybersecurity

Audio and transcripts never leave the customer's environment when the local model backend is
used. The container runs without root privileges, all interfaces require authentication
against the hospital's identity provider, and inputs are validated before they reach the
language model to reduce the effect of manipulated input.

## 5. Data handling and records

For data-protection reasons, Doku-Assistent does not record events or keep processing logs.
Intermediate results such as audio, transcripts and model outputs are deleted as soon as the
clinician has approved or discarded the draft; only the approved note is stored in the patient
record.

## 6. Hosting

The software is installed by the hospital's IT department on hardware chosen by the hospital.
