"""Parts of the AI assistant that need no database: retrieval, checks and the HTTP client."""

import json

import httpx
import pytest
from pydantic import SecretStr

from agilesim.api.deps import get_llm_client
from agilesim.assistant.checks import RateLimiter, check_claims, numbers_in, unverified_numbers
from agilesim.assistant.knowledge import (
    KnowledgeBase,
    default_knowledge_base,
    split_passages,
    tokenize,
)
from agilesim.assistant.llm import ANTHROPIC_VERSION, AnthropicClient, parse_reply
from agilesim.assistant.service import template_retro
from agilesim.assistant.tools import TOOL_NAMES
from agilesim.config import Settings
from agilesim.core.errors import AssistantUnavailableError, TooManyRequestsError

# --------------------------------------------------------------------------- retrieval (RAG)


def test_tokenize_drops_stop_words_and_plural_s():
    assert tokenize("What are the WIP limits of the cards?") == ["wip", "limit", "card"]
    assert tokenize("process class") == ["process", "class"]


def test_words_of_other_alphabets_are_kept():
    assert tokenize("Какой лимит WIP?") == ["какой", "лимит", "wip"]


def test_markdown_is_split_into_one_passage_per_section():
    passages = split_passages("# Title\nintro\n## One\nfirst line\nsecond\n\n## Two\ntext")
    assert [(p.title, p.text) for p in passages] == [("One", "first line second"), ("Two", "text")]


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What is the WIP limit in Testing?", "WIP limits"),
        ("How do we unblock a card?", "Blocked cards"),
        ("How is Lead Time counted?", "Metrics: Lead Time and Cycle Time"),
        ("Why is Cycle Time shorter than Lead Time?", "Metrics: Lead Time and Cycle Time"),
        ("Can Testing points help Development?", "Helping another stage"),
        ("What happens on day 7?", "Emergency card"),
        ("How do I add my own event with an effect?", "Own events with an effect"),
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


TEAM_FACTS = {
    "metrics": {
        "cards_done": 5,
        "money_earned": 405,
        "avg_lead_time_days": 4.6,
        "rank": 1,
        "cards_per_stage": {"analysis": 2, "development": 3, "testing": 2, "done": 5},
        "in_progress": [{"card": 104, "stage": "testing", "squares_left": 1}],
        "ready_to_move": [],
        "blocked_cards": [],
    },
    "card_flow": [
        {"card": 115, "value": 110, "pulled_day": 1, "done_day": 5, "lead_time_days": 5},
        {"card": 105, "value": 80, "pulled_day": 1, "done_day": 4, "lead_time_days": 4},
    ],
    "overview": {"day": 8, "days": 8, "wip_limits": {"analysis": 2, "testing": 2}},
}


def test_correct_claims_and_numbers_from_the_data_or_the_rules_pass():
    texts = [
        "Alpha finished 5 cards and earned $405; it is ranked 1.",
        "Average Lead Time 4.6 days; card 115 had a Lead Time of 5.",
        "3 cards in Development, and Testing holds 2 cards. Cards 104 and 105 matter.",
        "Try a WIP limit of 2 in Analysis from day 5; card 115 is worth 110.",
    ]
    assert check_claims(texts, TEAM_FACTS) == []


@pytest.mark.parametrize(
    "text",
    [
        "Card 115 earned $110 when it reached Done on day 5.",  # a card's money, not the total
        "Alpha could have earned $80 more by finishing card 104.",
        "Two cards were finished on day 5.",  # a count for one day, not the total
        "Alpha has 5 cards done, 2 cards in Analysis and 3 cards in Development.",
        "Revenue: $405 from 5 cards.",
        "The team earned seventy dollars from card 105.",  # "seventy" is not "seven"
        "Pulled cards 5 days before the WIP limits began.",  # 5 days, not card 5
        "Card 105 had a Lead Time of 4 days.",
    ],
)
def test_correct_sentences_in_other_wordings_pass(text: str):
    assert check_claims([text], TEAM_FACTS) == []


@pytest.mark.parametrize(
    ("text", "value", "field"),
    [
        ("Alpha finished 3 cards.", 3, "cards done"),
        ("Alpha finished three cards.", 3, "cards done"),
        ("The team earned $110.", 110, "money earned"),  # 110 is a card value, not the money
        ("Average Lead Time 5 days.", 5, "average Lead Time"),  # 4.6 may not become 5
        ("4 cards in Analysis.", 4, "cards in analysis"),
        ("The team is rank 2.", 2, "rank"),  # 2 appears in the data, but not as the rank
        ("Card 117 waited longest.", 117, "card number"),
        ("Alpha has 3 finished cards.", 3, "cards done"),
        ("Alpha made $110.", 110, "money earned"),
        ("rank: 2", 2, "rank"),
        ("Card 105 had a Lead Time of 5 days.", 5, "for card 105"),  # 5 is card 115's
        ("The Lead Time averaged 5 days.", 5, "average Lead Time"),
        ("Alpha earned $1,405.", 1405, "money earned"),
    ],
)
def test_a_typed_claim_must_match_its_own_field(text: str, value: float, field: str):
    [problem] = check_claims([text], TEAM_FACTS)
    assert problem.value == value
    assert field in problem.reason


def test_other_invented_numbers_are_reported_once():
    assert unverified_numbers(["2 cards, 40% faster", "again 40"], TEAM_FACTS) == [40.0]


def test_money_on_an_earlier_day_is_not_compared_with_the_final_total():
    # The data has no money per day, so the number is only reported as not in the data.
    [problem] = check_claims(["By day 4, Alpha had earned $210."], TEAM_FACTS)
    assert problem.value == 210
    assert problem.reason == "210 is not in the data"


def test_an_average_that_does_not_exist_yet_cannot_be_cited():
    facts = {"metrics": {"cards_done": 0, "avg_lead_time_days": None}, "card_flow": []}
    [problem] = check_claims(["Average Lead Time 3 days."], facts)
    assert "no average yet" in problem.reason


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


def test_the_retro_timeout_is_ten_seconds_by_default():
    assert Settings().assistant_retro_timeout_seconds == 10.0


# --------------------------------------------------------------------------- tools and template


def test_the_chat_reads_the_game_but_creates_no_events():
    # Q22: the AI no longer creates events; the scenario fixes them.
    assert TOOL_NAMES == ["get_game_overview", "get_team_metrics", "get_card_flow", "search_rules"]


def test_the_template_retro_uses_only_the_metrics():
    metrics = {
        "team": "Alpha",
        "cards_done": 5,
        "money_earned": 405,
        "avg_lead_time_days": 4.6,
        "blocked_cards": [104],
        "ready_to_move": [{"card": 105, "stage": "analysis"}],
        "in_progress": [{"card": 104}, {"card": 105}],
    }

    content = template_retro(metrics)

    assert content.summary == (
        "Team Alpha has 5 cards done and earned 405. The average Lead Time is 4.6 days."
    )
    assert content.went_well == ["5 cards reached Done."]
    assert content.to_improve == [
        "2 cards are still in progress on the board.",
        "Cards waiting in a ready column: 105.",
        "Blocked cards: 104.",
    ]
    assert len(content.experiments) == 2
    facts = {"metrics": metrics, "card_flow": [], "overview": {}}
    texts = [content.summary, *content.went_well, *content.to_improve, *content.experiments]
    assert check_claims(texts, facts) == []  # the template never invents a number


def test_the_template_retro_of_a_team_without_results_is_short():
    content = template_retro({"team": "Beta", "cards_done": 0, "money_earned": 0})

    assert content.summary == "Team Beta has 0 cards done and earned 0."
    assert (content.went_well, content.to_improve) == ([], [])
