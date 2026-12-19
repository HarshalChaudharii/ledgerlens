"""Model providers for configurations B and C.

- ``MockAgentProvider``: deterministic, offline. It reads **only the request** (the task block
  and tool results), chooses tools by a fixed policy and answers with ``decision.decide``. Its
  results verify behaviour; they say nothing about how a real model performs.
- ``ScriptedProvider``: canned turns, for failure-path tests (malformed output, invented
  citations, out-of-scope calls, obeying an injection, exhausting a budget).
- ``OpenAIAgentProvider``: the Responses API with function tools and a strict output schema,
  ``store=False``, no SDK retries, failures classified by billing (as in M2). It is built only
  behind ``--allow-live``; its tests use a mocked HTTP transport.

**Reservations.** ``reserve(request)`` is a per-request *upper bound* on usage, enforced before
the request is sent (the per-investigation token budget and the run's USD cap). Input: the
UTF-8 byte length of the exact serialized request plus a framing allowance. A byte-level BPE
token decodes to at least one byte, so a text never has more tokens than bytes; the allowance
covers special and formatting tokens per item and per tool. Output: the full output cap. A
reservation is not a forecast: forecasts (``investigation_eval.forecast``) are informational.
"""

import json
import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import openai

from ledgerlens.evaluation.openai_provider import _billing_for_status
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.investigation.decision import Observations, decide
from ledgerlens.investigation.prompts import AgentRequest, output_schema
from ledgerlens.investigation.protocol import rules_for_prompt
from ledgerlens.investigation.tools import MAX_K

_BLOCK = re.compile(r'<tool_result name="(\w+)" call="[^"]*">\n(.*?)\n</tool_result>', re.DOTALL)
_TASK = re.compile(r"<task>\n(.*?)\n</task>", re.DOTALL)


@dataclass(frozen=True)
class ModelTurn:
    kind: Literal["tool_call", "final"]
    usage: Usage
    tool: str | None = None
    arguments: Any = None
    call_id: str | None = None
    text: str | None = None
    served_model: str | None = None


class AgentProvider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def deterministic(self) -> bool: ...

    def reserve(self, request: AgentRequest) -> Usage: ...

    def respond(self, request: AgentRequest) -> ModelTurn: ...


FRAMING_BASE_TOKENS = 512
FRAMING_PER_ITEM_TOKENS = 16
FRAMING_PER_TOOL_TOKENS = 16


class ReservationError(Exception):
    """No defensible upper bound could be established: the request is not sent."""


def reserve_for(body: bytes, *, items: int, tools: int, max_output_tokens: int) -> Usage:
    """Input bound: every byte a token, plus framing; output bound: the full cap."""
    if max_output_tokens <= 0:
        raise ReservationError("no output cap")
    framing = (
        FRAMING_BASE_TOKENS + FRAMING_PER_ITEM_TOKENS * items + FRAMING_PER_TOOL_TOKENS * tools
    )
    return Usage(len(body) + framing, max_output_tokens)


def approx_tokens(data: bytes) -> int:
    """A deterministic stand-in for a tokenizer: one token per 4 bytes, rounded up."""
    return math.ceil(len(data) / 4)


def parse_request(request: AgentRequest) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    """The task and the tool results visible in a request, in order."""
    task: dict[str, Any] | None = None
    results: list[tuple[str, dict[str, Any]]] = []
    for message in request.messages:
        content = message.get("content")
        if not isinstance(content, str) or message["role"] == "system":
            continue
        if task is None and (found := _TASK.search(content)):
            task = json.loads(found.group(1))
        for name, body in _BLOCK.findall(content):
            results.append((name, json.loads(body)))
    if task is None:
        raise ValueError("the request has no task block")
    return task, results


def _issued(request: AgentRequest) -> list[tuple[str, dict[str, Any]]]:
    return [
        (m["tool_call"]["name"], m["tool_call"]["arguments"])
        for m in request.messages
        if "tool_call" in m
    ]


def _version_query(item: str, contract_id: str, version: dict[str, Any]) -> str:
    kind = "base agreement" if version["version"] == "base" else f"amendment {version['version']}"
    return (
        f"{item} unit price, supply agreement {contract_id}, {kind}, effective from "
        f"{version['effective_from']}"
    )


@dataclass
class MockAgentProvider:
    """A deterministic policy over the visible request. ``mode`` "agent" (C) chooses tools one
    at a time; "fixed" (B) answers from the results already in the request."""

    max_output_tokens: int = 2000
    name: str = "mock"
    model: str = "mock-investigator-v1"
    deterministic: bool = True

    def reserve(self, request: AgentRequest) -> Usage:
        return reserve_for(
            request.canonical(),
            items=len(request.messages),
            tools=len(request.tools),
            max_output_tokens=request.max_output_tokens,
        )

    def _next_call(
        self, task: dict[str, Any], obs: Observations, issued: list[tuple[str, dict[str, Any]]]
    ) -> tuple[str, dict[str, Any]] | None:
        done = {(name, json.dumps(args, sort_keys=True)) for name, args in issued}

        def fresh(name: str, args: dict[str, Any]) -> bool:
            return (name, json.dumps(args, sort_keys=True)) not in done

        plan: list[tuple[str, dict[str, Any]]] = [
            ("get_exception", {"exception_id": task["exception_id"]}),
            ("get_invoice", {"invoice_id": task["invoice_id"]}),
        ]
        scenario, po = task["scenario"], task["po_number"]
        if scenario in ("price_discrepancy", "quantity_discrepancy", "missing_authorization"):
            plan.append(("get_purchase_order", {"po_number": po}))
        if scenario == "quantity_discrepancy":
            plan.append(("get_goods_receipts", {"po_number": po}))
            if obs.exception is not None:
                for line in obs.exception["evidence"]["lines"]:
                    plan += [
                        ("get_invoice", {"invoice_id": i}) for i in line["prior_approved_invoices"]
                    ]
        if scenario == "potential_duplicate":
            plan.append(("find_similar_invoices", {"invoice_id": task["invoice_id"]}))
        if scenario == "missing_authorization":
            plan.append(("get_po_authorizations", {"po_number": po}))
        if scenario == "price_discrepancy" and obs.exception is not None:
            for item, info in sorted(obs.exception["contracts"].items()):
                by_version = {v["version"]: v for v in info["versions"]}
                for version in info["applicable_versions"]:
                    query = _version_query(item, info["contract_id"], by_version[version])
                    plan.append(("search_contracts", {"query": query, "k": MAX_K}))
        return next(((n, a) for n, a in plan if fresh(n, a)), None)

    def respond(self, request: AgentRequest) -> ModelTurn:
        task, results = parse_request(request)
        obs = Observations.from_results(results)
        if request.tools:  # agent mode
            step = self._next_call(task, obs, _issued(request))
            if step is not None:
                name, args = step
                usage = Usage(
                    approx_tokens(request.canonical()), approx_tokens(json.dumps(args).encode())
                )
                call_id = f"call-{len(_issued(request)) + 1}"
                return ModelTurn("tool_call", usage, tool=name, arguments=args, call_id=call_id)
        rules = rules_for_prompt(request.prompt_version)
        text = decide(task["exception_id"], obs, rules).model_dump_json()
        usage = Usage(approx_tokens(request.canonical()), approx_tokens(text.encode()))
        return ModelTurn("final", usage, text=text, served_model=self.model)


Step = tuple[str, Any] | Callable[[AgentRequest], "ModelTurn"]


@dataclass
class ScriptedProvider:
    """Plays fixed turns: ``("tool", (name, arguments))`` or ``("final", text)``; a callable
    turn receives the request. Past the script, it repeats the last turn. ``reservation``
    (default: ``tokens_per_turn``) lets tests make the reported usage exceed the bound."""

    turns: Sequence[Step]
    tokens_per_turn: tuple[int, int] = (100, 50)
    reservation: tuple[int, int] | None = None
    name: str = "scripted"
    model: str = "scripted-v1"
    deterministic: bool = True
    seen: list[AgentRequest] = field(default_factory=list)

    def reserve(self, request: AgentRequest) -> Usage:
        return Usage(*(self.reservation or self.tokens_per_turn))

    def respond(self, request: AgentRequest) -> ModelTurn:
        self.seen.append(request)
        turn = self.turns[min(len(self.seen), len(self.turns)) - 1]
        usage = Usage(*self.tokens_per_turn)
        if callable(turn):
            return turn(request)
        kind, payload = turn
        if kind == "tool":
            name, args = payload
            return ModelTurn(
                "tool_call", usage, tool=name, arguments=args, call_id=f"call-{len(self.seen)}"
            )
        return ModelTurn("final", usage, text=payload)


# --- OpenAI ---------------------------------------------------------------------------


def openai_body(request: AgentRequest, model: str, reasoning_effort: str | None) -> dict[str, Any]:
    """The Responses API request for one turn."""
    instructions = ""
    items: list[dict[str, Any]] = []
    for m in request.messages:
        if m["role"] == "system":
            instructions = m["content"]
        elif "tool_call" in m:
            call = m["tool_call"]
            items.append(
                {
                    "type": "function_call",
                    "call_id": call["id"],
                    "name": call["name"],
                    "arguments": json.dumps(call["arguments"], sort_keys=True),
                }
            )
        elif m["role"] == "tool":
            items.append(
                {"type": "function_call_output", "call_id": m["call_id"], "output": m["content"]}
            )
        else:
            items.append({"role": m["role"], "content": m["content"]})
    body: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": items,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "recommendation",
                "strict": True,
                "schema": output_schema(request.prompt_version),
            }
        },
        "max_output_tokens": request.max_output_tokens,
        "store": False,
    }
    if request.tools:
        body["tools"] = [{"type": "function", "strict": True, **spec} for spec in request.tools]
        body["parallel_tool_calls"] = False
    if reasoning_effort is not None:
        body["reasoning"] = {"effort": reasoning_effort}
    return body


@dataclass(frozen=True)
class OpenAIAgentProvider:
    client: openai.OpenAI
    model: str
    reasoning_effort: str | None = None
    name: str = "openai"
    deterministic: bool = False  # a live model: the perturbation check is skipped

    def reserve(self, request: AgentRequest) -> Usage:
        """The bound over the exact SDK body: instructions, input history, tool schemas,
        output format and model, serialized as sent (UTF-8)."""
        try:
            body = openai_body(request, self.model, self.reasoning_effort)
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError) as exc:  # fail closed: nothing is sent
            raise ReservationError(f"cannot serialize the request: {type(exc).__name__}") from None
        return reserve_for(
            data,
            items=len(body["input"]) + 1,  # + the instructions
            tools=len(body.get("tools", [])),
            max_output_tokens=request.max_output_tokens,
        )

    def respond(self, request: AgentRequest) -> ModelTurn:
        body = openai_body(request, self.model, self.reasoning_effort)
        try:
            response = self.client.responses.create(**body)
        except openai.APIConnectionError as exc:
            raise ProviderError(type(exc).__name__, billing="unknown") from None
        except openai.APIStatusError as exc:
            raise ProviderError(
                f"{type(exc).__name__}: HTTP {exc.status_code}",
                billing=_billing_for_status(exc.status_code),
            ) from None
        if response.usage is None:
            raise ProviderError("the response reported no usage", billing="unknown")
        usage = Usage(response.usage.input_tokens, response.usage.output_tokens)
        calls = [item for item in response.output if item.type == "function_call"]
        if calls:
            call = calls[0]
            try:
                arguments: Any = json.loads(call.arguments)
            except json.JSONDecodeError:
                arguments = call.arguments  # rejected by the toolbox as invalid arguments
            return ModelTurn(
                "tool_call",
                usage,
                tool=call.name,
                arguments=arguments,
                call_id=call.call_id,
                served_model=response.model,
            )
        if response.status != "completed":
            reason = response.incomplete_details.reason if response.incomplete_details else None
            raise ProviderError(
                f"response {response.status}: {reason}", billing="billed", usage=usage
            )
        return ModelTurn("final", usage, text=response.output_text, served_model=response.model)


def warm_openai_sdk() -> None:
    """Exercise the SDK offline, before the audited phase, so its lazy imports and cached
    platform metadata are loaded outside it (GPT review of d22df32, finding 1).

    A separate client on a mocked transport plays one function-call round and one final
    answer through the same parsing as ``OpenAIAgentProvider.respond``. No network, no key,
    no paid call. The audit allowlist is not widened.
    """
    import httpx2

    replies = iter(
        [
            {
                "type": "function_call",
                "id": "fc_warm",
                "call_id": "call-warm",
                "name": "get_exception",
                "arguments": '{"exception_id": "EX-warm"}',
                "status": "completed",
            },
            {
                "type": "message",
                "id": "msg_warm",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "{}", "annotations": []}],
            },
        ]
    )

    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "id": "resp_warm",
                "object": "response",
                "created_at": 0,
                "model": "warm-up",
                "status": "completed",
                "incomplete_details": None,
                "output": [next(replies)],
                "parallel_tool_calls": False,
                "tool_choice": "auto",
                "tools": [],
                "usage": {
                    "input_tokens": 1,
                    "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens": 1,
                    "output_tokens_details": {"reasoning_tokens": 0},
                    "total_tokens": 2,
                },
            },
        )

    client = openai.OpenAI(
        api_key="sk-warmup-offline-not-a-key",
        base_url="https://api.openai.com/v1",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    from ledgerlens.investigation.tools import tool_specs

    warm = OpenAIAgentProvider(client, "warm-up")
    first = AgentRequest(
        ({"role": "system", "content": "warm-up"}, {"role": "user", "content": "warm-up"}),
        tuple(tool_specs()),
        16,
    )
    turn = warm.respond(first)
    follow = AgentRequest(
        (
            *first.messages,
            {
                "role": "assistant",
                "tool_call": {
                    "id": "call-warm",
                    "name": turn.tool or "",
                    "arguments": turn.arguments,
                },
            },
            {"role": "tool", "call_id": "call-warm", "name": turn.tool, "content": "{}"},
        ),
        first.tools,
        16,
    )
    warm.respond(follow)
    client.close()
