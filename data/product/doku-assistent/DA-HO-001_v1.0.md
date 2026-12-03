---
synthetic: true
product: Doku-Assistent
doc_key: DA-HO-001
title: Human Oversight Concept
doc_type: human_oversight
version: 1.0
valid_from: 2026-03-01
---

## 1. Oversight by design

Doku-Assistent produces drafts only. The user interface shows the draft next to the transcript,
and nothing is stored in the patient record until the responsible clinician has reviewed and
approved it with their personal login. This keeps the clinician in control during the whole
period of use.

## 2. Understanding capacities and limitations

During onboarding, users learn what the software can and cannot do, including the error types
listed in the instructions for use. The interface shows a confidence indicator for the speech
recognition and marks statements the grounding check could not confirm, so that users can
monitor the operation and notice anomalies.

## 3. Automation bias

The onboarding training and a reminder on the approval screen explain the risk of approving
drafts without reading them. Approval requires the clinician to scroll through the complete
draft first.

## 4. Interpreting the output

Each statement links to the transcript passage it is based on, and each proposed ICD-10-GM code
shows the statement it was derived from, so that users can interpret why the output says what
it says.

## 5. Deciding not to use the output

The clinician can discard the whole draft, delete or edit any statement and reject any proposed
code. Discarded drafts are not stored.
