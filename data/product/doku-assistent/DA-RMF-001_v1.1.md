---
synthetic: true
product: Doku-Assistent
doc_key: DA-RMF-001
title: Risk Management File (summary)
doc_type: risk_management
version: 1.1
valid_from: 2026-09-15
supersedes: 1.0
change_note: Restructured for release 0.5; risk acceptability matrix extended to the ICD-10-GM suggestion step; post-market section removed, to be covered by a separate post-market surveillance plan (in preparation).
---

## 1. Risk management system

The manufacturer has established a risk management process for Doku-Assistent according to
ISO 14971 (Medical devices — Application of risk management to medical devices). The process
is documented in the quality management system, implemented by the product team and
maintained for the whole lifecycle of the software; this file is reviewed at every release.

## 2. Risk management plan

The risk management plan RMP-DA-02 defines scope, responsibilities, the risk acceptability
matrix (severity × probability, five levels each, now including the ICD-10-GM suggestion step)
and the verification activities for every risk control measure. It is approved by the head of
quality before development starts.

## 3. Hazard identification and analysis

Known and foreseeable hazards were identified in workshops with physicians and nurses and from
the literature on speech recognition errors. Main hazards: omitted or invented clinical
statements, wrong attribution of statements to speaker, wrong medication names or doses, and
wrong ICD-10-GM codes, each including risks to patient safety and to the fundamental right to
data protection.

## 4. Risk estimation and evaluation

For each hazard the probability of harm and its severity are estimated for intended use and
for reasonably foreseeable misuse, such as approving drafts without reading them or using the
software in emergency care, and evaluated against the acceptability matrix.

## 5. Risk control

Risks are first eliminated or reduced through design (grounding check that links every
statement to the transcript, mandatory clinician approval), then through protective measures
(orange warnings for unconfirmed statements, blocking of storage before approval), and finally
through information for safety in the instructions for use and onboarding training. All
residual risks are evaluated as acceptable in relation to the benefit of faster and more
complete documentation.

## 6. Testing for risk management

The effectiveness of risk control measures is verified by testing on the synthetic evaluation
set before each release; the results are documented in the verification report.
