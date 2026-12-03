"""A small client of the Anthropic Messages API, behind an interface the tests can replace.

Only what the assistant needs: a system prompt, messages, tool definitions and an optional
forced tool. The official SDK would bring the same over HTTP plus many features we do not use;
``httpx`` keeps the dependency list short and makes the HTTP exchange easy to test.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from agilesim.core.errors import AssistantUnavailableError

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504, 529})
RETRY_DELAYS_SECONDS = (1.0, 3.0)


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class LlmReply:
    """One answer of the model."""

    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    model: str
    input_tokens: int
    output_tokens: int
    # The content blocks exactly as returned; sent back unchanged in the next turn of a tool loop.
    content: list[dict[str, Any]] = field(default_factory=list)


class LlmClient(Protocol):
    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        tool_choice: dict[str, Any] | None = None,
    ) -> LlmReply: ...


def parse_reply(data: dict[str, Any]) -> LlmReply:
    content = data.get("content") or []
    texts = [block.get("text", "") for block in content if block.get("type") == "text"]
    calls = [
        ToolCall(block["id"], block["name"], dict(block.get("input") or {}))
        for block in content
        if block.get("type") == "tool_use"
    ]
    usage = data.get("usage") or {}
    return LlmReply(
        text="\n".join(t for t in texts if t).strip(),
        tool_calls=calls,
        stop_reason=str(data.get("stop_reason") or ""),
        model=str(data.get("model") or ""),
        input_tokens=int(usage.get("input_tokens") or 0),
        output_tokens=int(usage.get("output_tokens") or 0),
        content=list(content),
    )


class AnthropicClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 45.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._transport = transport
        self._sleep = sleep

    def complete(
        self,
        *,
        model: str,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int,
        tool_choice: dict[str, Any] | None = None,
    ) -> LlmReply:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
        }
        if tools:
            body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        with httpx.Client(timeout=self._timeout, transport=self._transport) as http:
            for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
                try:
                    response = http.post(
                        f"{self._base_url}/v1/messages", json=body, headers=headers
                    )
                except httpx.HTTPError as exc:
                    logger.warning("llm request failed", extra={"error": type(exc).__name__})
                    if attempt < len(RETRY_DELAYS_SECONDS):
                        self._sleep(RETRY_DELAYS_SECONDS[attempt])
                        continue
                    raise AssistantUnavailableError(
                        "The AI service did not answer, try again in a moment"
                    ) from exc
                if response.status_code in RETRY_STATUSES and attempt < len(RETRY_DELAYS_SECONDS):
                    logger.warning("llm busy, retrying", extra={"status": response.status_code})
                    self._sleep(RETRY_DELAYS_SECONDS[attempt])
                    continue
                if response.status_code >= 400:
                    logger.error(
                        "llm request refused",
                        extra={"status": response.status_code, "body": response.text[:300]},
                    )
                    raise AssistantUnavailableError(_refusal_message(response.status_code))
                return parse_reply(response.json())
        raise AssistantUnavailableError("The AI service did not answer, try again in a moment")


def _refusal_message(status: int) -> str:
    if status in (401, 403):
        return "The AI service refused the API key; ask the administrator to check it"
    if status in RETRY_STATUSES:
        return "The AI service is busy, try again in a moment"
    return "The AI service could not handle this request"
