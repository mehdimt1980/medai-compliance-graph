import pytest

from compliance_graph.tools.catalog import TOOLS, ToolError, call_tool, cited_ids
from compliance_graph.tools.guard import CypherRejectedError, static_check


@pytest.mark.parametrize(
    ("query", "reason"),
    [
        ("MATCH (n) DETACH DELETE n", "write"),
        ("CREATE (:X)", "write"),
        ("MATCH (n) SET n.x = 1", "write"),
        ("MATCH (n) MERGE (m:X)", "write"),
        ("LOAD CSV FROM 'file:///etc/passwd' AS l RETURN l", "LOAD CSV"),
        ("load csv from 'https://evil.example' as l return l", "LOAD CSV"),
        ("CALL apoc.load.json('http://x') YIELD value RETURN value", "APOC"),
        ("RETURN apoc.text.join(['a'], ',')", "APOC"),
        ("CALL dbms.components()", "dbms"),
        ("CALL db.createLabel('X')", "db.createLabel"),
        ("MATCH (n) RETURN n; MATCH (m) DELETE m", "one statement"),
        ("USE system SHOW USERS", "USE"),
        ("MATCH (n) /* x */ DETACH DELETE n", "write"),
    ],
)
def test_static_check_rejects(query: str, reason: str) -> None:
    with pytest.raises(CypherRejectedError, match=reason):
        static_check(query)


@pytest.mark.parametrize(
    "query",
    [
        "MATCH (r:Requirement) WHERE r.actor = $a RETURN count(r) AS n",
        "MATCH (n) WHERE n.statement CONTAINS 'DELETE' RETURN n.created_at",  # keywords in data
        "MATCH (n) // CREATE in a comment\nRETURN count(n)",
        "CALL db.index.fulltext.queryNodes('provision_text', $q) YIELD node RETURN node.uid",
        "MATCH (p:Provision) CALL { WITH p RETURN p.uid AS u } RETURN u",
        "MATCH (p:Provision) RETURN p.uid;",
    ],
)
def test_static_check_allows_reads(query: str) -> None:
    static_check(query)


def test_tool_inputs_are_validated_before_any_query() -> None:
    with pytest.raises(ToolError, match="Unknown tool"):
        call_tool(None, "neo4j", "drop_database", {})  # type: ignore[arg-type]
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(
            None,  # type: ignore[arg-type]
            "neo4j",
            "get_provision",
            {"regulation": "AI Act", "canonical_id": "art_9') DETACH DELETE n //"},
        )
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(None, "neo4j", "list_requirements", {"limit": 10_000})  # type: ignore[arg-type]
    with pytest.raises(ToolError, match="Invalid input"):
        call_tool(None, "neo4j", "assessment_status", {"unexpected": 1})  # type: ignore[arg-type]


def test_every_tool_has_a_closed_input_schema() -> None:
    for spec in TOOLS.values():
        schema = spec.json_schema()
        assert schema["type"] == "object"
        assert schema.get("additionalProperties") is False, spec.name


def test_cited_ids_collects_top_level_and_nested_ids() -> None:
    rows = [
        {"id": "req_1", "provision_id": "X/art_9", "evidence": [{"id": "DOC@1#2"}]},
        {"id": "req_2", "statement": "not an id", "evidence": []},
    ]
    assert cited_ids(rows) == {"req_1", "X/art_9", "DOC@1#2", "req_2"}


def test_database_rejections_become_tool_errors(monkeypatch) -> None:
    from neo4j.exceptions import CypherTypeError, ServiceUnavailable

    from compliance_graph.tools import catalog

    spec = catalog.TOOLS["read_cypher"]

    class TypeMismatchError(CypherTypeError):
        code = "Neo.ClientError.Statement.TypeError"
        message = "Type mismatch: expected String but was List"

    def raise_type_error(driver, db, params):
        raise TypeMismatchError("Type mismatch: expected String but was List")

    monkeypatch.setitem(
        catalog.TOOLS,
        "read_cypher",
        spec.__class__(spec.name, spec.description, spec.input_model, raise_type_error),
    )
    with pytest.raises(ToolError, match=r"Query failed: Neo\.ClientError\.Statement\.TypeError"):
        call_tool(None, "neo4j", "read_cypher", {"query": "MATCH (n) RETURN n.x + [1]"})

    def unavailable(driver, db, params):
        raise ServiceUnavailable("database down")

    monkeypatch.setitem(
        catalog.TOOLS,
        "read_cypher",
        spec.__class__(spec.name, spec.description, spec.input_model, unavailable),
    )
    with pytest.raises(ServiceUnavailable):
        call_tool(None, "neo4j", "read_cypher", {"query": "MATCH (n) RETURN count(n)"})
