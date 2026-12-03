---
synthetic: true
product: Doku-Assistent
doc_key: DA-DG-001
title: Data Governance for Development and Test Data
doc_type: data_governance
version: 1.0
valid_from: 2026-02-10
---

## 1. Design choices

No model is trained or fine-tuned by the manufacturer; pre-trained speech recognition and
language models are used. Data sets are therefore used for validation and testing only. The
choice of a German-language speech model and of structured output formats (SOAP note, nursing
entry) follows the intended purpose.

## 2. Data collection and origin

All test data are synthetic: 24 clinical encounters were written by the development team,
reviewed by a physician, and synthesised to audio with a text-to-speech system. No patient data
were collected, so no personal data and no original purpose of collection apply.

## 3. Data preparation

Gold notes and gold ICD-10-GM codes were annotated by a physician and checked by a second
annotator; disagreements were resolved in discussion. Transcripts were cleaned of annotation
artefacts and versioned together with the gold labels.

## 4. Assumptions

The test encounters are assumed to represent typical documentation situations on general
medical and surgical wards: admission, ward round and nursing handover, with common diagnoses
and medications.

## 5. Availability, quantity and suitability

24 encounters (12 development, 12 test) are available. The manufacturer considers this
sufficient to detect regressions between releases but not to estimate performance in clinical
use; a clinical performance study is planned before market release.

## 6. Data gaps

Known gaps: no recordings of real ward acoustics, few dialect speakers and no conversations with
interpreters. These gaps are listed as limitations in the instructions for use.
