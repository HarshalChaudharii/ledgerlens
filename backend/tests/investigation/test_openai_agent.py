"""OpenAI agent provider: the real SDK over a mocked HTTP transport (no network, no key)."""

import json
import socket
from collections.abc import Callable, Iterator
from typing import Any

import httpx2
import openai
import pytest

from ledgerlens.evaluation import investigation_eval
from ledgerlens.evaluation.providers import ProviderError
from ledgerlens.investigation.prompts import SYSTEM_PROMPT, AgentRequest
from ledgerlens.investigation.providers import (
    FRAMING_BASE_TOKENS,
    FRAMING_PER_ITEM_TOKENS,
    FRAMING_PER_TOOL_TOKENS,
    OpenAIAgentProvider,
    ReservationError,
    openai_body,
)
from ledgerlens.investigation.tools import tool_specs

SENTINEL_KEY = "sk-test-SENTINEL-never-leaks-0123456789"
MODEL = "gpt-6-luna"
Handler = Callable[[httpx2.Request], httpx2.Response]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def _client(handler: Handler) -> openai.OpenAI:
    return openai.OpenAI(
        api_key=SENTINEL_KEY,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )


def _final_message(text: str) -> dict[str, Any]:
    return {
        "type": "message",
        "id": "m1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def _response(output: list[dict[str, Any]], status: str = "completed") -> dict[str, Any]:
    return {
        "id": "resp_test",
        "object": "response",
        "created_at": 1_800_000_000,
        "model": f"{MODEL}-2026-11-01",
        "status": status,
        "incomplete_details": {"reason": "max_output_tokens"} if status != "completed" else None,
        "output": output,
        "parallel_tool_calls": False,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 80,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 1280,
        },
    }


REQUEST = AgentRequest(
    (
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "<task>\n{}\n</task>"},
        {
            "role": "assistant",
            "tool_call": {
                "id": "call-1",
                "name": "get_invoice",
                "arguments": {"invoice_id": "inv-001"},
            },
        },
        {
            "role": "tool",
            "call_id": "call-1",
            "name": "get_invoice",
            "content": '<tool_result name="get_invoice" call="call-1">\n{}\n</tool_result>',
        },
    ),
    tuple(tool_specs()),
    2000,
)


def test_request_body_maps_messages_tools_and_schema() -> None:
    body = openai_body(REQUEST, MODEL, None)
    assert body["instructions"] == SYSTEM_PROMPT
    assert body["store"] is False and body["parallel_tool_calls"] is False
    assert [i.get("type", i.get("role")) for i in body["input"]] == [
        "user",
        "function_call",
        "function_call_output",
    ]
    assert body["input"][1]["arguments"] == '{"invoice_id": "inv-001"}'
    assert {t["name"] for t in body["tools"]} == {s["name"] for s in tool_specs()}
    assert all(t["strict"] is True and t["type"] == "function" for t in body["tools"])
    assert body["text"]["format"]["strict"] is True
    assert "reasoning" not in body
    assert "tools" not in openai_body(AgentRequest(REQUEST.messages[:2], (), 2000), MODEL, "low")


def test_tool_call_and_final_turns_are_parsed() -> None:
    sent: list[dict[str, Any]] = []
    outputs: Iterator[list[dict[str, Any]]] = iter(
        [
            [
                {
                    "type": "function_call",
                    "id": "fc_1",
                    "call_id": "call-2",
                    "name": "get_purchase_order",
                    "arguments": '{"po_number": "PO-1042"}',
                    "status": "completed",
                }
            ],
            [
                {
                    "type": "message",
                    "id": "m1",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {"type": "output_text", "text": '{"label": "approve"}', "annotations": []}
                    ],
                }
            ],
        ]
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        assert request.headers["authorization"] == f"Bearer {SENTINEL_KEY}"
        return httpx2.Response(200, json=_response(next(outputs)))

    provider = OpenAIAgentProvider(_client(handler), MODEL)
    call = provider.respond(REQUEST)
    assert (call.kind, call.tool, call.arguments, call.call_id) == (
        "tool_call",
        "get_purchase_order",
        {"po_number": "PO-1042"},
        "call-2",
    )
    final = provider.respond(REQUEST)
    assert (final.kind, final.text, final.usage.input_tokens) == (
        "final",
        '{"label": "approve"}',
        1200,
    )
    assert sent[0]["model"] == MODEL and SENTINEL_KEY not in json.dumps(sent)


@pytest.mark.parametrize(
    ("status", "billing"),
    [(400, "not_billed"), (429, "not_billed"), (500, "unknown"), (408, "unknown")],
)
def test_http_errors_are_classified_by_billing(status: int, billing: str) -> None:
    provider = OpenAIAgentProvider(
        _client(lambda r: httpx2.Response(status, json={"error": {"message": "x"}})), MODEL
    )
    with pytest.raises(ProviderError) as error:
        provider.respond(REQUEST)
    assert error.value.billing == billing
    assert SENTINEL_KEY not in str(error.value)


def test_a_truncated_final_answer_is_billed() -> None:
    message = [
        {
            "type": "message",
            "id": "m1",
            "role": "assistant",
            "status": "incomplete",
            "content": [{"type": "output_text", "text": '{"lab', "annotations": []}],
        }
    ]
    provider = OpenAIAgentProvider(
        _client(lambda r: httpx2.Response(200, json=_response(message, "incomplete"))), MODEL
    )
    with pytest.raises(ProviderError) as error:
        provider.respond(REQUEST)
    assert error.value.billing == "billed" and error.value.usage is not None


def test_the_reservation_covers_the_bytes_the_sdk_sends() -> None:
    sent: list[bytes] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.append(request.content)
        return httpx2.Response(200, json=_response([_final_message('{"label": "approve"}')]))

    provider = OpenAIAgentProvider(_client(handler), MODEL)
    reserved = provider.reserve(REQUEST)
    provider.respond(REQUEST)
    body = openai_body(REQUEST, MODEL, None)
    framing = FRAMING_BASE_TOKENS + FRAMING_PER_ITEM_TOKENS * (len(body["input"]) + 1)
    framing += FRAMING_PER_TOOL_TOKENS * len(body["tools"])
    # every byte of the exact serialized body counts as a token, plus the framing allowance
    assert reserved.input_tokens == len(json.dumps(body, ensure_ascii=False).encode()) + framing
    assert reserved.input_tokens >= len(sent[0]) + framing  # what actually went over the wire
    assert reserved.output_tokens == REQUEST.max_output_tokens


def test_a_request_that_cannot_be_serialized_is_refused_unsent() -> None:
    calls: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(1)
        return httpx2.Response(500)

    bad = AgentRequest(({"role": "user", "content": object()},), (), 10)
    provider = OpenAIAgentProvider(_client(handler), MODEL)
    with pytest.raises(ReservationError):
        provider.reserve(bad)
    assert calls == []


def test_a_live_config_needs_allow_live_before_any_client_or_key(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no client may be created without --allow-live")

    monkeypatch.setattr("ledgerlens.evaluation.openai_provider.make_client", forbidden)
    config = investigation_eval.EVALUATIONS_DIR / "configs" / "m5-investigation-live.toml"
    assert investigation_eval.main(["--config", str(config), "--out", str(tmp_path)]) == 5
    assert list(tmp_path.iterdir()) == []
