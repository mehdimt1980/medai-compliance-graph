"""OpenAI adapters against a mocked HTTP transport (no key or network needed)."""

import json

import httpx
import openai
import pytest

from compliance_graph.providers.base import Message, ProviderError
from compliance_graph.providers.openai_provider import OpenAIProvider
from compliance_graph.providers.tools import OpenAIToolProvider, ToolCall, ToolTurn


def client(handler) -> openai.OpenAI:
    return openai.OpenAI(
        api_key="test-key",
        base_url="https://api.test/v1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )


def chat_response(content: str | None, finish: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "c1",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-6-luna",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {"role": "assistant", "content": content},
                }
            ],
        },
    )


def test_json_provider_sends_schema_and_returns_content() -> None:
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return chat_response('{"requirements": []}')

    provider = OpenAIProvider("gpt-6-luna", client=client(handler))
    out = provider.complete_json("sys", [Message("user", "u")], {"title": "Extraction Result"})
    assert out == '{"requirements": []}'
    assert seen["messages"][0] == {"role": "system", "content": "sys"}
    assert seen["response_format"]["type"] == "json_schema"
    assert seen["response_format"]["json_schema"]["name"] == "Extraction_Result"


def test_json_provider_fails_loudly_on_truncation_and_api_errors() -> None:
    truncated = OpenAIProvider("m", client=client(lambda r: chat_response("{", "length")))
    with pytest.raises(ProviderError, match="truncated"):
        truncated.complete_json("s", [Message("user", "u")], {})
    broken = OpenAIProvider(
        "m", client=client(lambda r: httpx.Response(400, json={"error": {"message": "bad"}}))
    )
    with pytest.raises(ProviderError, match="OpenAI API error"):
        broken.complete_json("s", [Message("user", "u")], {})


def test_tool_provider_translates_messages_and_parses_function_calls() -> None:
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "r1",
                "object": "response",
                "created_at": 0,
                "model": "gpt-6-luna",
                "status": "completed",
                "parallel_tool_calls": True,
                "tool_choice": "auto",
                "tools": [],
                "output": [
                    {
                        "type": "function_call",
                        "id": "fc1",
                        "call_id": "call_1",
                        "name": "get_provision",
                        "arguments": '{"regulation": "AI Act", "canonical_id": "art_9"}',
                        "status": "completed",
                    }
                ],
            },
        )

    provider = OpenAIToolProvider("gpt-6-luna", api_key=None, client=client(handler))
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "q"}]},
        ToolTurn(tool_calls=[ToolCall("t1", "search_provisions", {"query": "x"})]).as_message(),
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}],
        },
    ]
    tools = [{"name": "get_provision", "description": "d", "input_schema": {"type": "object"}}]
    turn = provider.complete_tools("system prompt", messages, tools)
    assert turn.tool_calls == [
        ToolCall("call_1", "get_provision", {"regulation": "AI Act", "canonical_id": "art_9"})
    ]
    assert seen["instructions"] == "system prompt"
    assert [i.get("type", i.get("role")) for i in seen["input"]] == [
        "user",
        "function_call",
        "function_call_output",
    ]
    assert seen["tools"][0] == {
        "type": "function",
        "name": "get_provision",
        "description": "d",
        "parameters": {"type": "object"},
        "strict": False,
    }
