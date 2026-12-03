import json

import anyio
import pytest
from mcp import Client

from compliance_graph import mcp_server
from compliance_graph.tools import catalog

ROW = {"id": "02024R1689-20260727/art_9.par_1", "path": "Art. 9(1)", "text": "A risk ..."}


@pytest.fixture
def stub_tools(monkeypatch):
    calls = []

    def fake(driver, database, name, arguments):
        calls.append((name, arguments))
        if name == "read_cypher":
            raise catalog.ToolError("write or admin clauses are not allowed")
        return [ROW]

    monkeypatch.setattr(catalog, "call_tool", fake)
    return calls


def run(coro):
    return anyio.run(coro)


def test_lists_the_catalog_as_read_only_tools(stub_tools) -> None:
    async def main():
        async with Client(mcp_server.build_server(None, "neo4j")) as client:
            return await client.list_tools()

    result = run(main)
    names = {t.name for t in result.tools}
    assert names == set(catalog.TOOLS)
    for tool in result.tools:
        assert tool.annotations.read_only_hint and not tool.annotations.destructive_hint
        assert tool.input_schema["additionalProperties"] is False


def test_call_tool_returns_rows_and_errors_as_tool_errors(stub_tools) -> None:
    async def main():
        async with Client(mcp_server.build_server(None, "neo4j")) as client:
            ok = await client.call_tool("search_provisions", {"query": "risk management"})
            bad = await client.call_tool("read_cypher", {"query": "MATCH (n) DELETE n"})
            return ok, bad

    ok, bad = run(main)
    assert not ok.is_error
    assert json.loads(ok.content[0].text)["rows"] == [ROW]
    assert ok.structured_content == {"rows": [ROW]}
    assert bad.is_error and "not allowed" in bad.content[0].text
    assert stub_tools[0] == ("search_provisions", {"query": "risk management"})


def test_provision_resource(stub_tools) -> None:
    async def main():
        async with Client(mcp_server.build_server(None, "neo4j")) as client:
            templates = await client.list_resource_templates()
            content = await client.read_resource("provision://ai_act/art_9.par_1")
            return templates, content

    templates, content = run(main)
    assert templates.resource_templates[0].uri_template == "provision://{regulation}/{canonical_id}"
    assert json.loads(content.contents[0].text)["rows"] == [ROW]
    assert stub_tools[-1] == (
        "get_provision",
        {"regulation": "AI Act", "canonical_id": "art_9.par_1"},
    )
