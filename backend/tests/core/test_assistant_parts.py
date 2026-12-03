"""Parts of the AI assistant that need no database: retrieval, checks and the HTTP client."""

import json

import httpx
import pytest
from pydantic import SecretStr

from agilesim.api.deps import get_llm_client
from agilesim.assistant.checks import RateLimiter, numbers_in, unverified_numbers
from agilesim.assistant.knowledge import (
    KnowledgeBase,
    default_knowledge_base,
    split_passages,
    tokenize,
)
from agilesim.assistant.llm import ANTHROPIC_VERSION, AnthropicClient, parse_reply
from agilesim.config import Settings
from agilesim.core.errors import AssistantUnavailableError, TooManyRequestsError

# --------------------------------------------------------------------------- retrieval (RAG)


def test_tokenize_drops_stop_words_and_plural_s():
    assert tokenize("What are the WIP limits of the cards?") == ["wip", "limit", "card"]
    assert tokenize("process class") == ["process", "class"]


def test_markdown_is_split_into_one_passage_per_section():
    passages = split_passages("# Title\nintro\n## One\nfirst line\nsecond\n\n## Two\ntext")
    assert [(p.title, p.text) for p in passages] == [("One", "first line second"), ("Two", "text")]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What is the WIP limit in Testing?", "WIP limits"),
        ("How do we unblock a card?", "Blocked cards"),
        ("How is Lead Time counted?", "Metrics: Lead Time"),
        ("Can Testing points help Development?", "Helping another stage"),
        ("What happens on day 7?", "Emergency card"),
    ],
)
def test_the_rules_answer_typical_questions(question: str, expected: str):
    hits = default_knowledge_base().search(question)
    assert expected in [hit.title for hit in hits]


def test_best_passage_comes_first_and_the_limit_is_kept():
    hits = default_knowledge_base().search("WIP limit", limit=2)
    assert len(hits) == 2
    assert hits[0].title == "WIP limits"
    assert hits[0].score >= hits[1].score


def test_a_question_outside_the_rules_finds_nothing():
    assert default_knowledge_base().search("best pizza recipe") == []
    assert KnowledgeBase([]).search("anything") == []


# --------------------------------------------------------------------------- number checks


def test_numbers_are_collected_from_nested_data():
    facts = {"a": 3, "b": [1.5, {"c": "card 104"}], "d": None, "e": True}
    assert numbers_in(facts) == {3.0, 1.5, 104.0}


def test_numbers_from_the_data_and_the_rules_are_verified():
    facts = {"money_earned": 330, "avg_lead_time_days": 4.67, "cards": [{"card": 104}]}
    texts = ["Card 104 earned $330.", "Lead Time 4.7 days, about 5.", "WIP limit 3, day 8."]
    assert unverified_numbers(texts, facts) == []


def test_invented_numbers_are_reported_once():
    facts = {"cards_done": 2}
    assert unverified_numbers(["2 cards, 40% faster", "again 40"], facts) == [40.0]


def test_rate_limiter_allows_the_limit_then_refuses_until_the_window_passes():
    now = [0.0]
    limiter = RateLimiter(limit=2, window=60, clock=lambda: now[0])
    limiter.check("f1")
    limiter.check("f1")
    limiter.check("f2")  # another facilitator has a budget of their own
    with pytest.raises(TooManyRequestsError, match="try again in 61 seconds"):
        limiter.check("f1")
    now[0] = 60.0
    limiter.check("f1")


# --------------------------------------------------------------------------- HTTP client

MESSAGE = {
    "model": "claude-test",
    "stop_reason": "tool_use",
    "content": [
        {"type": "text", "text": "Let me look."},
        {"type": "tool_use", "id": "tu_1", "name": "get_team_metrics", "input": {"team": "A"}},
    ],
    "usage": {"input_tokens": 120, "output_tokens": 30},
}


def make_client(handler, sleeps: list[float] | None = None) -> AnthropicClient:
    recorded = sleeps if sleeps is not None else []
    return AnthropicClient(
        "test-key",
        base_url="https://llm.test",
        transport=httpx.MockTransport(handler),
        sleep=recorded.append,
    )


def complete(client: AnthropicClient, **extra):
    return client.complete(
        model="claude-test",
        system="system",
        messages=[{"role": "user", "content": "hi"}],
        tools=[{"name": "t", "description": "d", "input_schema": {"type": "object"}}],
        max_tokens=100,
        **extra,
    )


def test_the_client_sends_the_request_and_parses_text_tools_and_usage():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=MESSAGE)

    reply = complete(make_client(handler), tool_choice={"type": "tool", "name": "t"})

    request = seen[0]
    assert str(request.url) == "https://llm.test/v1/messages"
    assert request.headers["x-api-key"] == "test-key"
    assert request.headers["anthropic-version"] == ANTHROPIC_VERSION
    body = json.loads(request.content)
    assert body["model"] == "claude-test"
    assert body["system"] == "system"
    assert body["tools"][0]["name"] == "t"
    assert body["tool_choice"] == {"type": "tool", "name": "t"}
    assert reply.text == "Let me look."
    assert reply.tool_calls[0].name == "get_team_metrics"
    assert reply.tool_calls[0].arguments == {"team": "A"}
    assert (reply.input_tokens, reply.output_tokens) == (120, 30)
    assert reply.stop_reason == "tool_use"
    assert reply.content == MESSAGE["content"]


def test_no_tools_means_no_tools_field():
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=MESSAGE)

    make_client(handler).complete(
        model="m", system="s", messages=[{"role": "user", "content": "x"}], tools=[], max_tokens=5
    )
    assert "tools" not in seen[0]
    assert "tool_choice" not in seen[0]


def test_a_busy_service_is_retried():
    answers = [httpx.Response(529, json={}), httpx.Response(200, json=MESSAGE)]
    sleeps: list[float] = []
    reply = complete(make_client(lambda _: answers.pop(0), sleeps))
    assert reply.model == "claude-test"
    assert sleeps == [1.0]


def test_a_service_that_stays_busy_gives_up_with_a_clear_message():
    sleeps: list[float] = []
    with pytest.raises(AssistantUnavailableError, match="busy"):
        complete(make_client(lambda _: httpx.Response(503, json={}), sleeps))
    assert sleeps == [1.0, 3.0]


def test_a_wrong_key_is_not_retried():
    sleeps: list[float] = []
    with pytest.raises(AssistantUnavailableError, match="API key"):
        complete(make_client(lambda _: httpx.Response(401, json={}), sleeps))
    assert sleeps == []


def test_a_bad_request_is_reported():
    with pytest.raises(AssistantUnavailableError, match="could not handle"):
        complete(make_client(lambda _: httpx.Response(400, json={"error": "x"})))


def test_network_errors_are_retried_then_reported():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    sleeps: list[float] = []
    with pytest.raises(AssistantUnavailableError, match="did not answer"):
        complete(make_client(handler, sleeps))
    assert sleeps == [1.0, 3.0]


def test_an_empty_answer_is_parsed_safely():
    reply = parse_reply({})
    assert reply.text == ""
    assert reply.tool_calls == []
    assert (reply.input_tokens, reply.output_tokens) == (0, 0)


# --------------------------------------------------------------------------- configuration


def test_the_assistant_is_switched_on_only_with_a_key():
    assert Settings(anthropic_api_key=None).assistant_enabled is False
    assert Settings(anthropic_api_key=SecretStr("  ")).assistant_enabled is False
    with_key = Settings(anthropic_api_key=SecretStr("test-key"))
    assert with_key.assistant_enabled is True
    assert isinstance(get_llm_client(with_key), AnthropicClient)
    assert get_llm_client(Settings(anthropic_api_key=None)) is None
