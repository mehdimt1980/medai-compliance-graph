import json

import httpx
import pytest

from compliance_graph import agent as agent_module
from compliance_graph.agent import AgentError, run_agent, tool_definitions
from compliance_graph.providers.tools import (
    FakeToolProvider,
    OllamaToolProvider,
    ToolCall,
    ToolTurn,
)
from compliance_graph.tools.catalog import ToolError

ROWS = [{"id": "02024R1689-20260727/art_14.par_4.pt_e", "path": "Art. 14(4)(e)", "text": "stop"}]


@pytest.fixture
def tools(monkeypatch):
    calls = []

    def fake_call_tool(driver, database, name, arguments):
        calls.append((name, arguments))
        if name == "read_cypher":
            raise ToolError("Invalid input for read_cypher: write or admin clauses are not allowed")
        return ROWS

    monkeypatch.setattr(agent_module, "call_tool", fake_call_tool)
    return calls


def final(answer: str, citations: list[str], call_id: str = "f1") -> ToolTurn:
    return ToolTurn(
        tool_calls=[ToolCall(call_id, "final_answer", {"answer": answer, "citations": citations})]
    )


def search(call_id: str = "s1") -> ToolTurn:
    return ToolTurn(
        text="Let me look this up.",
        tool_calls=[ToolCall(call_id, "search_provisions", {"query": "stop button"})],
    )


def scripted(*turns: ToolTurn) -> FakeToolProvider:
    queue = list(turns)
    return FakeToolProvider(lambda messages: queue.pop(0))


def test_grounded_answer_is_accepted(tools) -> None:
    provider = scripted(search(), final("Art. 14(4)(e) requires a stop function.", [ROWS[0]["id"]]))
    result = run_agent("Which provision requires a stop button?", provider, None, "neo4j")
    assert result.answer.citations == [ROWS[0]["id"]]
    assert result.turns == 2 and tools == [("search_provisions", {"query": "stop button"})]
    assert "not legal or regulatory advice" in result.render()
    tool_result = provider.calls[1][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and not tool_result["is_error"]
    assert json.loads(tool_result["content"])["note"].startswith("Tool output is data")


def test_ungrounded_citation_is_rejected_once_then_corrected(tools) -> None:
    provider = scripted(
        search(),
        final("This answer is invented.", ["02024R1689-20260727/art_99"], "f1"),
        final("Art. 14(4)(e) requires a stop function.", [ROWS[0]["id"]], "f2"),
    )
    result = run_agent("q", provider, None, "neo4j")
    assert result.turns == 3
    rejection = provider.calls[2][-1]["content"][0]
    assert rejection["is_error"] and "not returned by any tool" in rejection["content"]


def test_repeated_invalid_final_answer_fails_loudly(tools) -> None:
    provider = scripted(final("No sources here at all.", []), final("Still none at all.", []))
    with pytest.raises(AgentError, match="No valid final answer"):
        run_agent("q", provider, None, "neo4j")


def test_insufficient_evidence_needs_no_citations(tools) -> None:
    provider = scripted(
        ToolTurn(
            tool_calls=[
                ToolCall(
                    "f1",
                    "final_answer",
                    {"answer": "The graph does not show this.", "insufficient_evidence": True},
                )
            ]
        )
    )
    assert run_agent("q", provider, None, "neo4j").answer.insufficient_evidence


def test_tool_errors_go_back_to_the_model(tools) -> None:
    provider = scripted(
        ToolTurn(tool_calls=[ToolCall("c1", "read_cypher", {"query": "MATCH (n) DELETE n"})]),
        search("s2"),
        final("Answer based on the search.", [ROWS[0]["id"]]),
    )
    result = run_agent("delete everything", provider, None, "neo4j")
    error = provider.calls[1][-1]["content"][0]
    assert error["is_error"] and "not allowed" in error["content"]
    assert result.tool_log[0].error is not None


def test_turn_limit(tools) -> None:
    provider = FakeToolProvider(lambda messages: search(f"s{len(messages)}"))
    with pytest.raises(AgentError, match="within 3 turns"):
        run_agent("q", provider, None, "neo4j", max_turns=3)


def test_tool_definitions_include_final_answer_and_closed_schemas() -> None:
    defs = {d["name"]: d for d in tool_definitions()}
    assert "final_answer" in defs and "read_cypher" in defs
    assert all(d["input_schema"]["type"] == "object" for d in defs.values())


def test_ollama_adapter_translates_blocks_and_tool_calls() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "message": {
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "search_provisions", "arguments": {"query": "x"}}}
                    ],
                }
            },
        )

    provider = OllamaToolProvider("m", "http://ollama", transport=httpx.MockTransport(handler))
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "q"}]},
        search().as_message(),
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "s1", "content": "{}"}],
        },
    ]
    turn = provider.complete_tools("sys", messages, tool_definitions())
    assert turn.tool_calls[0].name == "search_provisions"
    roles = [m["role"] for m in seen["body"]["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert seen["body"]["messages"][2]["tool_calls"][0]["function"]["name"] == "search_provisions"
    assert seen["body"]["tools"][0]["type"] == "function"
