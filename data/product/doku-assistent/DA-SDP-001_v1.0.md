---
synthetic: true
product: Doku-Assistent
doc_key: DA-SDP-001
title: Software Development Plan
doc_type: software_lifecycle
version: 1.0
valid_from: 2026-01-15
---

## 1. Lifecycle model

Doku-Assistent is developed according to IEC 62304 (Medical device software — Software life
cycle processes), software safety class B. Development follows two-week iterations; each
release passes requirements review, design review, implementation, verification and
validation before it is released.

## 2. Risk management in development

Each software requirement is traced to the hazards in the risk management file. Changes that
affect a risk control measure require a new risk evaluation before they are merged.

## 3. Information security in development

Dependencies are pinned and scanned for known vulnerabilities in continuous integration;
secrets are never stored in the repository; access to the build pipeline requires two-factor
authentication. A threat model covering prompt injection, manipulated audio input and model
substitution is updated at every release.

## 4. Verification and validation

Unit and integration tests run on every change without network access. Before each release,
the full pipeline is evaluated on the synthetic test set (speech recognition word error rate,
note completeness, ICD-10-GM code accuracy) and validated in a usability study with clinicians
in a simulated ward setting.

## 5. Configuration management and SOUP

All software items, models and prompts are versioned; SOUP items (speech recognition model,
language model, FHIR library) are listed with version and known anomalies in the SOUP list.
