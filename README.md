# MedAI Compliance Graph

A knowledge-graph copilot for checking a medical AI product against the **EU AI Act**
(Regulation (EU) 2024/1689) and the **Medical Device Regulation** (Regulation (EU) 2017/745).

> **Research prototype. Not legal or regulatory advice.** This project is not a substitute for a
> notified body, a regulatory affairs professional or legal counsel. Extracted requirements,
> evidence links and assessments are machine-assisted and may be wrong or incomplete. Every
> output cites its source so that it can be checked by a qualified person.

## Status

Phase 1 of 5 (in progress): scaffold, Neo4j schema, regulation ingestion from official EU
sources, LLM requirement extraction with provenance, human review CLI, extraction evaluation.

## Sources and reuse

Regulation texts are retrieved from the Publications Office of the European Union (Cellar /
EUR-Lex). Every stored provision records its CELEX number, source URL and retrieval date.
EU legal texts published on EUR-Lex may be reused under the Commission's reuse policy
(Commission Decision 2011/833/EU); only the Official Journal version is authentic.

Harmonised standards (e.g. ISO 13485, ISO 14971, IEC 62304) are copyrighted and are referenced
by number and title only. Their text is not included.

All product documentation in this repository is synthetic.
