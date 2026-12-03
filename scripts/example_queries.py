"""Run example queries against Neo4j and write them with their output to markdown.

Usage: uv run python scripts/example_queries.py 1 docs/phase1_example_queries.md
       uv run python scripts/example_queries.py 2 docs/phase2_example_queries.md
       uv run python scripts/example_queries.py 3 docs/phase3_example_queries.md
All queries are read-only and parameterised.
"""

from __future__ import annotations

import sys
from pathlib import Path

from compliance_graph.config import get_settings
from compliance_graph.graph.db import open_driver

QUERIES: list[tuple[str, str, dict]] = [
    (
        "Requirements on providers in AI Act Art. 9–15, per article",
        """
MATCH (v:RegulationVersion)-[:HAS_PROVISION]->(a:Provision {kind: 'article'})
WHERE v.celex STARTS WITH '02024R1689' AND a.canonical_id IN $articles
MATCH (a)-[:HAS_PART*0..]->(:Provision)-[:STATES]->(r:Requirement {actor: 'provider'})
WITH a, count(r) AS requirements,
     sum(CASE WHEN r.actor_explicit THEN 0 ELSE 1 END) AS implicit_actor
RETURN a.path AS article, a.heading AS heading, requirements, implicit_actor
ORDER BY toInteger(substring(a.canonical_id, 4))
""",
        {"articles": [f"art_{n}" for n in range(9, 16)]},
    ),
    (
        "A few of them, with their exact source (Art. 9)",
        """
MATCH (r:Requirement {actor: 'provider'})-[:QUOTES]->(q:Provision)
WHERE q.celex STARTS WITH '02024R1689' AND q.canonical_id STARTS WITH 'art_9.'
RETURN q.path AS cites, r.modality AS modality, r.statement AS statement
ORDER BY q.uid, r.quote_start LIMIT 6
""",
        {},
    ),
    (
        "Full provenance of one requirement",
        """
MATCH (r:Requirement)-[:QUOTES]->(q:Provision {canonical_id: $cid})
MATCH (unit:Provision)-[:STATES]->(r)
MATCH (v:RegulationVersion {celex: q.celex})
MATCH (r)-[:EXTRACTED_IN]->(run:ExtractionRun)
OPTIONAL MATCH (r)-[:ACTOR_BASIS]->(basis:Provision)
RETURN r.statement AS statement, r.source_quote AS quote, q.path AS quoted_provision,
       unit.path AS extracted_from, v.celex AS text_version, v.source_url AS source,
       v.retrieved_at AS retrieved_at, r.actor AS actor, basis.path AS actor_basis,
       run.provider + ':' + run.model AS produced_by, run.prompt_sha AS prompt,
       r.review_status AS review_status
LIMIT 1
""",
        {"cid": "art_12.par_1"},
    ),
    (
        "Requirements by regulation, actor and modality",
        """
MATCH (p:Provision)-[:STATES]->(r:Requirement)
RETURN p.regulation AS regulation, r.actor AS actor, r.modality AS modality, count(*) AS n
ORDER BY regulation, n DESC
""",
        {},
    ),
    (
        "In-scope provisions changed by the Digital Omnibus on AI (Regulation (EU) 2026/1744)",
        """
MATCH (v:RegulationVersion)-[:AMENDED_BY]->(m:Regulation {celex_base: $amending})
MATCH (v)-[:HAS_PROVISION]->(:Provision)-[:HAS_PART*0..]->(p:Provision)
WHERE any(marker IN p.amendment_markers WHERE marker STARTS WITH $amending)
  AND p.kind IN ['paragraph', 'point', 'subpoint', 'section']
RETURN p.path AS provision, [x IN p.amendment_markers WHERE x STARTS WITH $amending] AS how
ORDER BY p.uid
""",
        {"amending": "32026R1744"},
    ),
    (
        "Application dates as stated in the stored (amended) text of AI Act Art. 113",
        """
MATCH (p:Provision {celex: '02024R1689-20260727'})
WHERE p.canonical_id STARTS WITH 'art_113.pt_c.' OR p.canonical_id = 'art_113.pt_d'
RETURN p.path AS provision, p.text AS text, p.amendment_markers AS markers,
       p.validity_status AS validity_status
ORDER BY p.canonical_id
""",
        {},
    ),
    (
        "Review status of all requirements",
        """
MATCH (r:Requirement)
RETURN r.review_status AS status, r.extraction_method AS method, count(*) AS n
ORDER BY status
""",
        {},
    ),
]


PHASE2_QUERIES: list[tuple[str, str, dict]] = [
    (
        "Assessment: assumptions and what it cites",
        """
MATCH (a:Assessment {id: $assessment})-[:ABOUT]->(p:Product)
OPTIONAL MATCH (a)-[:CITES]->(c)
RETURN p.name AS product, a.assumptions AS assumptions,
       collect(coalesce(c.path, c.label)) AS cites
""",
        {"assessment": "ASM-DA-001"},
    ),
    (
        "Gaps: applicable in-scope requirements judged without evidence in any document version",
        """
MATCH (a:Assessment {id: $assessment})-[:IN_SCOPE]->(unit:Provision)-[:STATES]->(r:Requirement)
WHERE r.review_status IN ['proposed', 'accepted']
  AND r.actor IN a.applicable_actors AND r.modality IN a.applicable_modalities
  AND EXISTS { (:JudgingRun)-[:JUDGED {ok: true}]->(r) }
  AND NOT EXISTS { (:Section)-[e:EVIDENCES]->(r) WHERE e.status <> 'rejected' }
MATCH (r)-[:QUOTES]->(q:Provision)
RETURN unit.regulation AS regulation, q.path AS provision, r.statement AS requirement
ORDER BY regulation, provision
""",
        {"assessment": "ASM-DA-001"},
    ),
    (
        "Outdated evidence: requirements evidenced only by superseded document versions",
        """
MATCH (:Assessment {id: $assessment})-[:IN_SCOPE]->(:Provision)-[:STATES]->(r:Requirement)
MATCH (old:Document)-[:HAS_SECTION]->(s:Section)-[e:EVIDENCES]->(r)
WHERE old.valid_to IS NOT NULL AND e.status <> 'rejected'
  AND NOT EXISTS {
    (cur:Document)-[:HAS_SECTION]->(:Section)-[e2:EVIDENCES]->(r)
    WHERE cur.valid_to IS NULL AND e2.status <> 'rejected'
  }
MATCH (newer:Document)-[:SUPERSEDES]->(old), (r)-[:QUOTES]->(q:Provision)
RETURN q.path AS provision, s.label AS evidence_was_in, old.valid_to AS valid_until,
       newer.id AS superseded_by, newer.change_note AS change_note
""",
        {"assessment": "ASM-DA-001"},
    ),
    (
        "Contradictions between current documents",
        """
MATCH (a:Section)-[c:CONTRADICTS]->(b:Section)
RETURN a.label AS section_a, c.quote_a AS says_a, b.label AS section_b, c.quote_b AS says_b,
       c.status AS status, c.provider + ':' + c.model AS found_by
""",
        {},
    ),
    (
        "Evidence trail for human oversight (AI Act Art. 14(4))",
        """
MATCH (r:Requirement)-[:QUOTES]->(q:Provision)
WHERE q.canonical_id STARTS WITH 'art_14.par_4' AND q.celex STARTS WITH '02024R1689'
OPTIONAL MATCH (d:Document)-[:HAS_SECTION]->(s:Section)-[e:EVIDENCES]->(r)
WHERE d.valid_to IS NULL
RETURN q.path AS provision, s.label AS section, e.strength AS strength, e.quote AS quote
ORDER BY provision, strength
""",
        {},
    ),
]


PHASE3_QUERIES: list[tuple[str, str, dict]] = [
    (
        "What changed in AI Act Art. 10 between text versions, and why",
        """
MATCH (old:Provision)-[n:NEXT_VERSION]->(new:Provision)
WHERE old.canonical_id STARTS WITH 'art_10' AND n.own_text_changed
RETURN old.path AS provision, old.celex AS from_text, new.celex AS to_text, n.reasons AS why
UNION
MATCH (p:Provision)-[r:REMOVED_IN]->(v:RegulationVersion)
WHERE p.canonical_id STARTS WITH 'art_10'
RETURN p.path + ' (removed)' AS provision, p.celex AS from_text, v.celex AS to_text,
       r.reasons AS why
""",
        {},
    ),
    (
        "AI Act Art. 10(5) as of a date (text in force then)",
        """
MATCH (v:RegulationVersion)-[:HAS_PROVISION]->(:Provision)-[:HAS_PART*0..]->(p:Provision)
WHERE v.celex IN ['32024R1689', '02024R1689-20260727'] AND p.canonical_id = $cid
  AND v.valid_from <= $day AND (v.valid_to IS NULL OR v.valid_to > $day)
RETURN v.celex AS text_version, p.path AS provision, substring(p.text, 0, 140) AS text
""",
        {"cid": "art_10.par_5", "day": "2026-03-01"},
    ),
    (
        "When the requirements for Art. 6(1) (Annex I) high-risk systems apply, per version",
        """
MATCH (rule:ApplicationRule {condition_key: 'art_6_1'})-[:STATED_IN]->(p:Provision)
MATCH (v:RegulationVersion {celex: p.celex})
RETURN v.celex AS text_version, v.valid_from AS text_valid_from, v.valid_to AS text_valid_to,
       p.path AS stated_in, rule.applies_from AS applies_from, rule.quote AS quote
ORDER BY text_valid_from
""",
        {},
    ),
    (
        "AI Act requirements that substantially overlap MDR requirements",
        """
MATCH (a:Requirement)-[o:OVERLAPS_WITH]->(m:Requirement)
WHERE o.relation IN ['equivalent', 'overlapping'] AND o.status <> 'rejected'
MATCH (a)-[:QUOTES]->(qa:Provision), (m)-[:QUOTES]->(qm:Provision)
RETURN qa.path AS ai_act, qm.path AS mdr, o.relation AS relation,
       substring(o.rationale, 0, 120) AS rationale
ORDER BY ai_act
""",
        {},
    ),
    (
        "Evidence reuse: AI Act requirements without current full evidence whose overlapping MDR "
        "requirement is evidenced",
        """
MATCH (:Assessment {id: $assessment})-[:IN_SCOPE]->(:Provision)-[:STATES]->(a:Requirement)
WHERE NOT EXISTS {
  (d:Document)-[:HAS_SECTION]->(:Section)-[e:EVIDENCES {strength: 'full'}]->(a)
  WHERE d.valid_to IS NULL AND e.status <> 'rejected'
}
MATCH (a)-[o:OVERLAPS_WITH]->(m:Requirement)
WHERE o.relation IN ['equivalent', 'overlapping']
MATCH (d:Document)-[:HAS_SECTION]->(s:Section)-[e:EVIDENCES {strength: 'full'}]->(m)
WHERE d.valid_to IS NULL AND e.status <> 'rejected'
MATCH (a)-[:QUOTES]->(qa:Provision), (m)-[:QUOTES]->(qm:Provision)
RETURN qa.path AS ai_act_requirement, o.relation AS relation, qm.path AS mdr_requirement,
       collect(DISTINCT s.label) AS evidence_to_check
""",
        {"assessment": "ASM-DA-001"},
    ),
    (
        "Two assessments of the same product: what each relies on",
        """
MATCH (a:Assessment)-[:ABOUT]->(:Product {name: 'Doku-Assistent'})
OPTIONAL MATCH (a)-[:CITES]->(p:Provision)
RETURN a.id AS assessment, collect(p.regulation + ' ' + p.path) AS cites_provisions
ORDER BY assessment
""",
        {},
    ),
]


def _cell(value: object) -> str:
    text = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    text = text.replace("|", "\\|").replace("\n", " ")
    return text if len(text) <= 160 else text[:159] + "…"


def main(phase: str, out: Path) -> None:
    settings = get_settings()
    queries = {"1": QUERIES, "2": PHASE2_QUERIES, "3": PHASE3_QUERIES}[phase]
    lines = [
        f"# Phase {phase} example queries",
        "",
        "Generated by `scripts/example_queries.py` against the local graph. Research "
        "prototype; not legal or regulatory advice.",
        "",
    ]
    with open_driver(settings) as driver:
        for title, query, params in queries:
            records, _, _ = driver.execute_query(
                query, params, database_=settings.neo4j_database, routing_="r"
            )
            lines += [f"## {title}", "", "```cypher", query.strip(), "```", ""]
            if params:
                lines += [f"Parameters: `{params}`", ""]
            if not records:
                lines += ["(no rows)", ""]
                continue
            keys = list(records[0].keys())
            lines.append("| " + " | ".join(keys) + " |")
            lines.append("|" + "---|" * len(keys))
            for record in records:
                lines.append("| " + " | ".join(_cell(record[k]) for k in keys) + " |")
            lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
