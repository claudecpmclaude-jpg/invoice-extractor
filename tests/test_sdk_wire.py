"""Runs the real Anthropic SDK against a mocked HTTP transport, so the request that would
go over the wire (headers, schema, document block) is checked without an API key."""

import json

import anthropic
import pytest
from conftest import GOOD

from invoicex.extractor import ClaudeExtractor, ExtractionRefused

httpx2 = pytest.importorskip("httpx2")


def make_client(response: dict, seen: dict) -> anthropic.Anthropic:
    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["beta"] = request.headers.get("anthropic-beta")
        return httpx2.Response(200, json=response)

    return anthropic.Anthropic(
        api_key="test-key",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


def message(content, stop_reason="end_turn"):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1234, "output_tokens": 321},
    }


def test_wire_format_and_parsing():
    seen: dict = {}
    client = make_client(message([{"type": "text", "text": json.dumps(GOOD)}]), seen)
    result = ClaudeExtractor(client).extract(b"%PDF-1.7 x", "application/pdf")

    body = seen["body"]
    assert seen["beta"] == "server-side-fallback-2026-07-01"
    assert body["fallbacks"] == "default"
    assert body["output_config"]["effort"] == "low"
    schema = body["output_config"]["format"]["schema"]
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert schema["additionalProperties"] is False
    assert body["messages"][0]["content"][0]["type"] == "document"
    assert result.invoice.total == 4200
    assert result.input_tokens == 1234


def test_refusal_from_the_api():
    seen: dict = {}
    client = make_client(message([], stop_reason="refusal"), seen)
    with pytest.raises(ExtractionRefused):
        ClaudeExtractor(client).extract(b"%PDF-1.7 x", "application/pdf")
