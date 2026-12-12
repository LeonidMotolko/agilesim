"""The AI assistant endpoints with a scripted language model instead of the real one."""

import copy
import json
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from agilesim.api.deps import get_budget_limiter, get_llm_client, get_rate_limiter
from agilesim.assistant.checks import RateLimiter
from agilesim.assistant.llm import LlmReply, ToolCall
from agilesim.assistant.prompts import SYSTEM_PROMPT
from agilesim.assistant.service import FREE_TEXT_OFF
from agilesim.config import get_settings
from agilesim.core.errors import AssistantUnavailableError
from tests.api.conftest import (
    auth_header,
    create_session,
    create_team,
    join,
    register_facilitator,
)
from tests.api.test_events import name_marketing_cards
from tests.api.test_game import EMERGENCY_NUMBER, Game, new_game

pytestmark = pytest.mark.db

Step = LlmReply | Callable[[dict[str, Any]], LlmReply] | Exception


def text_reply(text: str, model: str = "claude-test") -> LlmReply:
    return LlmReply(
        text=text,
        tool_calls=[],
        stop_reason="end_turn",
        model=model,
        input_tokens=100,
        output_tokens=20,
        content=[{"type": "text", "text": text}],
    )


def tool_reply(name: str, arguments: dict[str, Any], call_id: str = "tu_1") -> LlmReply:
    return LlmReply(
        text="",
        tool_calls=[ToolCall(call_id, name, arguments)],
        stop_reason="tool_use",
        model="claude-test",
        input_tokens=100,
        output_tokens=20,
        content=[{"type": "tool_use", "id": call_id, "name": name, "input": arguments}],
    )


class ScriptedLlm:
    """Plays the given steps in order and records every request."""

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.requests: list[dict[str, Any]] = []

    def complete(self, **request: Any) -> LlmReply:
        self.requests.append(copy.deepcopy(request))
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, LlmReply):
            return step
        return step(request)


def app_of(client: TestClient) -> FastAPI:
    return cast(FastAPI, client.app)


def last_tool_result(request: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    block = request["messages"][-1]["content"][0]
    assert block["type"] == "tool_result"
    return json.loads(block["content"]), block["is_error"]


@pytest.fixture
def game(client: TestClient, db: Session) -> Game:
    """A session whose facilitator lets her typed text go to the AI (US-23 AC1)."""
    return new_game(client, db, settings={"ai_free_text": True})


@pytest.fixture
def use_llm(client: TestClient) -> Callable[..., ScriptedLlm]:
    """Switch the assistant on with a scripted model; a fresh rate limiter for every test."""
    app_of(client).dependency_overrides[get_rate_limiter] = lambda: RateLimiter(100, 600)
    app_of(client).dependency_overrides[get_budget_limiter] = lambda: RateLimiter(1000, 86400)

    def install(*steps: Step) -> ScriptedLlm:
        llm = ScriptedLlm(*steps)
        app_of(client).dependency_overrides[get_llm_client] = lambda: llm
        return llm

    return install


def chat(game: Game, message: str, **extra: Any):
    url = f"/v1/sessions/{game.session_id}/assistant/chat"
    return game.client.post(url, json={"message": message, **extra}, headers=game.facilitator)


def drafts(game: Game) -> list[dict]:
    url = f"/v1/sessions/{game.session_id}/assistant/drafts"
    response = game.client.get(url, headers=game.facilitator)
    assert response.status_code == 200, response.text
    return response.json()


def review(game: Game, draft_id: str, **body: Any):
    url = f"/v1/sessions/{game.session_id}/assistant/drafts/{draft_id}/review"
    return game.client.post(url, json=body, headers=game.facilitator)


# --------------------------------------------------------------------------- switched off


def test_without_a_key_the_assistant_is_off_and_the_game_still_works(client: TestClient, game):
    status = client.get("/v1/assistant/status", headers=game.facilitator)
    assert status.status_code == 200
    assert status.json()["enabled"] is False
    assert "search_rules" in status.json()["tools"]

    response = chat(game, "Hello")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "assistant_disabled"
    assert game.board()["day"] == 1


def test_status_names_the_models_when_switched_on(client: TestClient, game, use_llm):
    use_llm()
    body = client.get("/v1/assistant/status", headers=game.facilitator).json()
    settings = get_settings()
    assert body["enabled"] is True
    assert body["chat_model"] == settings.assistant_chat_model
    assert body["fast_model"] == settings.assistant_fast_model


# --------------------------------------------------------------------------- chat with tools


def test_the_chat_needs_the_opt_in_for_typed_text(client: TestClient, db: Session, use_llm):
    use_llm(text_reply("Hello."))
    game = new_game(client, db)  # ai_free_text is off by default (US-23 AC1)

    refused = chat(game, "Hello")
    client.patch(
        f"/v1/sessions/{game.session_id}/settings",
        json={"ai_free_text": True},
        headers=game.facilitator,
    )

    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == FREE_TEXT_OFF
    assert chat(game, "Hello").status_code == 200


def test_chat_reads_the_numbers_through_a_tool(game, use_llm):
    def answer(request: dict[str, Any]) -> LlmReply:
        result, is_error = last_tool_result(request)
        assert is_error is False
        assert result["team"] == "Alpha"
        assert result["cards_done"] == 0
        assert result["wip_limits_enabled"] is False
        assert {c["card"] for c in result["in_progress"]} == {2, 3, 4, 5, 6}
        return text_reply("Alpha has 0 cards done and 5 cards in Analysis.")

    llm = use_llm(tool_reply("get_team_metrics", {"team": "alpha"}), answer)

    response = chat(game, "How is team Alpha doing?")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reply"] == "Alpha has 0 cards done and 5 cards in Analysis."
    assert body["tools_used"] == [
        {"name": "get_team_metrics", "arguments": {"team": "alpha"}, "is_error": False}
    ]
    assert (body["input_tokens"], body["output_tokens"]) == (200, 40)
    first = llm.requests[0]
    assert first["system"].startswith(SYSTEM_PROMPT)
    assert first["model"] == get_settings().assistant_chat_model
    assert {tool["name"] for tool in first["tools"]} == {
        "get_game_overview",
        "get_team_metrics",
        "get_card_flow",
        "search_rules",
    }
    assert first["messages"] == [{"role": "user", "content": "How is team Alpha doing?"}]


def test_overview_and_card_flow_tools(game, use_llm):
    seen: dict[str, Any] = {}

    def after_overview(request: dict[str, Any]) -> LlmReply:
        seen["overview"] = last_tool_result(request)[0]
        return tool_reply("get_card_flow", {"team": "Alpha"}, "tu_2")

    def after_flow(request: dict[str, Any]) -> LlmReply:
        seen["flow"] = last_tool_result(request)[0]
        return text_reply("Done.")

    use_llm(tool_reply("get_game_overview", {}), after_overview, after_flow)
    assert chat(game, "Overview please").status_code == 200

    overview = seen["overview"]
    assert overview["day"] == 1
    assert overview["days"] == 8
    assert overview["teams"] == ["Alpha"]
    assert overview["wip_limits"] == {"analysis": 2, "development": 3, "testing": 2}
    pulled = {card["card"]: card["pulled_day"] for card in seen["flow"]["cards"]}
    assert pulled == {2: 1, 3: 1, 4: 1, 5: 1, 6: 1}  # card 1 is still in the backlog


def test_the_overview_says_which_events_can_still_be_applied(game, use_llm):
    seen: dict[str, Any] = {}

    def after_overview(request: dict[str, Any]) -> LlmReply:
        seen["overview"] = last_tool_result(request)[0]
        return text_reply("Done.")

    for _ in range(2):  # day 3: the day-2 event was skipped, the day-3 event is new
        assert game.next_day().status_code == 200
    use_llm(tool_reply("get_game_overview", {}), after_overview)
    assert chat(game, "Which events can I apply?").status_code == 200

    can_apply = {event["day"]: event["can_apply"] for event in seen["overview"]["events"]}
    assert can_apply[2] is False
    assert can_apply[3] is True


def test_an_unknown_team_goes_back_to_the_model_as_an_error(game, use_llm):
    seen: list[tuple[dict, bool]] = []

    def answer(request: dict[str, Any]) -> LlmReply:
        seen.append(last_tool_result(request))
        return text_reply("There is no team Zeta; the team is Alpha.")

    use_llm(tool_reply("get_team_metrics", {"team": "Zeta"}), answer)
    body = chat(game, "And team Zeta?").json()

    result, is_error = seen[0]
    assert is_error is True
    assert "Alpha" in result["error"]
    assert body["tools_used"][0]["is_error"] is True


def test_rules_questions_are_answered_from_the_knowledge_base(game, use_llm):
    seen: list[dict] = []

    def answer(request: dict[str, Any]) -> LlmReply:
        seen.append(last_tool_result(request)[0])
        return text_reply("From day 5: Analysis 2, Development 3, Testing 2.")

    use_llm(tool_reply("search_rules", {"query": "WIP limits"}), answer)
    assert chat(game, "What are the WIP limits?").status_code == 200
    assert seen[0]["passages"][0]["title"] == "WIP limits"


def test_an_empty_rules_query_is_refused(game, use_llm):
    seen: list[tuple[dict, bool]] = []

    def answer(request: dict[str, Any]) -> LlmReply:
        seen.append(last_tool_result(request))
        return text_reply("Ok.")

    use_llm(tool_reply("search_rules", {"query": " "}), answer)
    chat(game, "rules?")
    assert seen[0][1] is True


def test_the_chat_can_no_longer_create_an_event(client: TestClient, game, use_llm):
    seen: list[tuple[dict, bool]] = []

    def answer(request: dict[str, Any]) -> LlmReply:
        seen.append(last_tool_result(request))
        return text_reply("I cannot create events; the scenario fixes them.")

    use_llm(tool_reply("propose_event", {"title": "X", "description": "Y"}), answer)
    body = chat(game, "Propose an event about focus").json()

    result, is_error = seen[0]
    assert is_error is True
    assert result["error"] == "Unknown tool propose_event"  # Q22: the tool is gone
    assert body["created_events"] == []
    events = client.get(f"/v1/sessions/{game.session_id}/events", headers=game.facilitator)
    assert events.json() == []


def test_tool_rounds_are_limited(game, use_llm):
    def step(request: dict[str, Any]) -> LlmReply:
        if request["tool_choice"] == {"type": "none"}:
            return text_reply("Here is what I found.")
        return tool_reply("get_game_overview", {})

    rounds = get_settings().assistant_max_tool_rounds
    llm = use_llm(*([step] * (rounds + 1)))
    body = chat(game, "Loop").json()
    assert body["reply"] == "Here is what I found."
    assert len(llm.requests) == rounds + 1
    assert len(body["tools_used"]) == rounds


def test_history_is_trimmed_and_starts_with_the_user(game, use_llm):
    history = [
        {"role": "assistant" if i % 2 == 0 else "user", "content": f"turn {i}"} for i in range(15)
    ]
    llm = use_llm(text_reply("ok"))
    assert chat(game, "latest", history=history).status_code == 200
    sent = llm.requests[0]["messages"]
    assert sent[0]["role"] == "user"
    assert len(sent) <= 13
    assert sent[-1] == {"role": "user", "content": "latest"}


def test_only_the_facilitator_of_the_session_can_use_its_assistant(
    client: TestClient, game, use_llm
):
    use_llm(text_reply("never"))
    stranger = register_facilitator(client, "other@x.com")
    url = f"/v1/sessions/{game.session_id}/assistant/chat"
    assert client.post(url, json={"message": "hi"}, headers=stranger).status_code == 403
    assert client.post(url, json={"message": "hi"}, headers=game.player).status_code == 403
    assert client.post(url, json={"message": "hi"}).status_code == 401


def test_a_too_long_or_empty_message_is_rejected(game, use_llm):
    use_llm()
    assert chat(game, "x" * 1001).status_code == 422
    assert chat(game, "").status_code == 422


def test_a_failing_model_answers_503(game, use_llm):
    use_llm(AssistantUnavailableError("The AI service did not answer, try again in a moment"))
    response = chat(game, "Hello")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "assistant_unavailable"


def test_requests_are_rate_limited(client: TestClient, game, use_llm):
    use_llm(text_reply("1"), text_reply("2"), text_reply("3"))
    limiter = RateLimiter(2, 600)
    app_of(client).dependency_overrides[get_rate_limiter] = lambda: limiter
    assert chat(game, "a").status_code == 200
    assert chat(game, "b").status_code == 200
    response = chat(game, "c")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "too_many_requests"


def test_the_daily_budget_of_all_facilitators_together_is_limited(
    client: TestClient, game, use_llm
):
    use_llm(text_reply("1"), text_reply("2"))
    budget = RateLimiter(1, 86400)
    app_of(client).dependency_overrides[get_budget_limiter] = lambda: budget
    assert chat(game, "a").status_code == 200
    other = register_facilitator(client, "second@x.com")  # a new account does not help
    session = client.post(
        "/v1/sessions", json={"name": "Other group", "ai_free_text": True}, headers=other
    ).json()
    url = f"/v1/sessions/{session['id']}/assistant/chat"
    response = client.post(url, json={"message": "b"}, headers=other)
    assert response.status_code == 429
    assert "daily budget" in response.json()["error"]["message"]


# --------------------------------------------------------------------------- event proposal


def propose(game: Game, hint: str = ""):
    url = f"/v1/sessions/{game.session_id}/assistant/event-proposal"
    return game.client.post(url, json={"hint": hint}, headers=game.facilitator)


# Day 2 of the test game: Marketing push pulls the most valuable backlog card, card 1.
EVENT = {
    "title": "Customer on the phone",
    "description": "A key customer asks for a demo tomorrow: pull card 1 now.",
    "action": "pull_cards",
    "cards": [1],
    "reason": "Five cards are in Analysis and none is finished.",
}
OUTSIDE = "The AI proposed an action outside the allowed list; the draft was discarded"


def to_day_two(db: Session, game: Game) -> Game:
    name_marketing_cards(db, None)  # the test cards are 1..6: the event pulls by value
    assert game.next_day().status_code == 200
    return game


@pytest.fixture
def day_two(db: Session, game: Game) -> Game:
    return to_day_two(db, game)


def test_the_ai_words_the_scheduled_event_and_nothing_changes_yet(
    client: TestClient, day_two: Game, use_llm
):
    llm = use_llm(tool_reply("submit_event", EVENT))
    response = propose(day_two, "something about focus")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["event"]["title"] == "Marketing push"  # the scheduled event, unchanged
    assert (body["event"]["source"], body["event"]["status"]) == ("template", "proposed")
    assert (body["title"], body["action"]) == (EVENT["title"], "pull_cards")
    assert body["description"] == EVENT["description"]
    assert body["affected"] == [{"team_id": day_two.team_id, "team_name": "Alpha", "cards": [1]}]
    assert body["reason"] == EVENT["reason"]
    assert body["model"] == "claude-test"
    request = llm.requests[0]
    assert request["model"] == get_settings().assistant_fast_model
    assert request["tool_choice"] is None  # asked for in the prompt, not forced
    assert [tool["name"] for tool in request["tools"]] == ["submit_event"]
    prompt = request["messages"][0]["content"]
    assert "something about focus" in prompt  # the opt-in is on in this session
    assert '"team": "Alpha"' in prompt
    assert '"effect": "pull_cards"' in prompt
    assert '{"Alpha": [1]}' in prompt

    events = client.get(f"/v1/sessions/{day_two.session_id}/events", headers=day_two.facilitator)
    assert [(e["title"], e["status"]) for e in events.json()] == [("Marketing push", "proposed")]
    assert day_two.card(1)["stage"] == "backlog"
    assert [(d["id"], d["kind"], d["status"]) for d in drafts(day_two)] == [
        (body["draft_id"], "event", "draft")
    ]


def test_the_hint_is_sent_only_with_the_opt_in(client: TestClient, db: Session, use_llm):
    game = to_day_two(db, new_game(client, db))  # ai_free_text off
    llm = use_llm(tool_reply("submit_event", EVENT))

    assert propose(game, "my secret wish").status_code == 201

    prompt = llm.requests[0]["messages"][0]["content"]
    assert "my secret wish" not in prompt
    assert "(none)" in prompt


TYPED = "Anna is late, Boris covers"


def add_own_event(game: Game, title: str):
    body = {
        "title": title,
        "description": "Read aloud by the facilitator.",
        "effect": "skip_roll",
        "stage": "testing",
    }
    url = f"/v1/sessions/{game.session_id}/events"
    return game.client.post(url, json=body, headers=game.facilitator)


def test_without_the_opt_in_nothing_the_facilitator_typed_goes_to_the_model(
    client: TestClient, db: Session, use_llm
):
    """US-23 AC1: with the opt-in off the model gets "Team 1" for the team, no session name and
    the facilitator's own events by their effect only; her answer names the real team again."""
    game = to_day_two(db, new_game(client, db))  # ai_free_text off; session "Group 1"
    assert add_own_event(game, TYPED).status_code == 201
    labelled = {**EVENT, "title": "Team 1 must focus", "reason": "Team 1 started five cards."}
    llm = use_llm(
        tool_reply("submit_event", labelled),
        tool_reply("submit_retro", retro_answer("Team 1 has 0 cards done on day 2.")),
    )

    proposal = propose(game)
    feedback = retro(game)

    assert proposal.status_code == 201, proposal.text
    assert feedback.status_code == 201, feedback.text
    assert len(llm.requests) == 2
    for request in llm.requests:
        prompt = request["messages"][0]["content"]
        for typed in (TYPED, "Alpha", "Group 1"):
            assert typed not in prompt
        assert "Team 1" in prompt
        assert "custom event: skip_roll testing" in prompt
    assert '{"Team 1": [1]}' in llm.requests[0]["messages"][0]["content"]
    body = proposal.json()
    assert (body["title"], body["reason"]) == ("Alpha must focus", "Alpha started five cards.")
    assert body["affected"][0]["team_name"] == "Alpha"
    [event_draft] = [d for d in drafts(game) if d["kind"] == "event"]
    assert json.loads(event_draft["content"])["title"] == "Alpha must focus"
    assert feedback.json()["source"] == "ai"
    assert feedback.json()["content"]["summary"] == "Alpha has 0 cards done on day 2."


def test_without_the_opt_in_an_edited_event_wording_is_not_sent(
    client: TestClient, db: Session, use_llm
):
    game = to_day_two(db, new_game(client, db))  # ai_free_text off
    llm = use_llm(tool_reply("submit_event", EVENT), tool_reply("submit_event", EVENT, "tu_2"))
    draft_id = propose(game).json()["draft_id"]
    approved = review(
        game, draft_id, approve=True, title="Anna's big call", description="Anna wants card 1."
    )
    assert approved.status_code == 200, approved.text
    assert game.events()[0]["title"] == "Anna's big call"

    assert propose(game).status_code == 201

    prompt = llm.requests[1]["messages"][0]["content"]
    assert "Anna" not in prompt
    assert '"title": "Marketing push"' in prompt  # the scenario's own text


def test_with_the_opt_in_the_typed_texts_are_sent_as_before(
    client: TestClient, db: Session, use_llm
):
    game = to_day_two(db, new_game(client, db, settings={"ai_free_text": True}))
    assert add_own_event(game, TYPED).status_code == 201
    llm = use_llm(tool_reply("submit_event", EVENT))

    assert propose(game).status_code == 201

    prompt = llm.requests[0]["messages"][0]["content"]
    assert TYPED in prompt
    assert '"session": "Group 1"' in prompt
    assert '{"Alpha": [1]}' in prompt


def test_a_proposal_needs_a_scheduled_event_waiting_today(game, db: Session, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    no_event = propose(game)  # day 1 has no event
    to_day_two(db, game)
    game.dismiss_events()

    decided = propose(game)

    for response in (no_event, decided):
        assert response.status_code == 409
        assert response.json()["error"]["message"] == "No scheduled event waits today"


def test_a_proposal_without_a_key_answers_503(day_two: Game):
    response = propose(day_two)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "assistant_disabled"


def test_an_invalid_event_is_repaired_once(day_two: Game, use_llm):
    llm = use_llm(
        tool_reply("submit_event", {**EVENT, "title": "x" * 100}),
        tool_reply("submit_event", EVENT, "tu_2"),
    )
    assert propose(day_two).status_code == 201
    repair = llm.requests[1]["messages"][-1]["content"][0]
    assert repair["type"] == "tool_result"
    assert "title" in repair["content"]


def test_an_answer_without_the_tool_is_repaired_once(day_two: Game, use_llm):
    llm = use_llm(text_reply("Here is an idea..."), tool_reply("submit_event", EVENT))
    assert propose(day_two).status_code == 201
    assert "did not call submit_event" in llm.requests[1]["messages"][-1]["content"]


def test_an_answer_cut_off_at_the_token_limit_is_repaired(day_two: Game, use_llm):
    cut = replace(tool_reply("submit_event", {"title": EVENT["title"]}), stop_reason="max_tokens")
    llm = use_llm(cut, tool_reply("submit_event", EVENT, "tu_2"))
    assert propose(day_two).status_code == 201
    assert "cut off" in llm.requests[1]["messages"][-1]["content"][0]["content"]


def test_an_event_that_stays_invalid_is_not_saved(day_two: Game, use_llm):
    use_llm(tool_reply("submit_event", {"title": "x"}), tool_reply("submit_event", {"title": "y"}))
    response = propose(day_two)
    assert response.status_code == 503
    assert drafts(day_two) == []


def test_an_action_outside_the_allowed_list_is_repaired_once(day_two: Game, use_llm):
    llm = use_llm(
        tool_reply("submit_event", {**EVENT, "action": "dev_roll_bonus"}),
        tool_reply("submit_event", EVENT, "tu_2"),
    )

    assert propose(day_two).status_code == 201
    repair = llm.requests[1]["messages"][-1]["content"][0]["content"]
    assert "the action must be one of: pull_cards" in repair


@pytest.mark.parametrize(
    "wrong",
    [{"action": "emergency_card"}, {"cards": [5]}],  # card 5 is in Analysis, not pulled
    ids=["action", "card"],
)
def test_an_action_that_stays_outside_the_list_discards_the_draft(
    day_two: Game, use_llm, wrong: dict
):
    answer = tool_reply("submit_event", {**EVENT, **wrong})
    use_llm(answer, answer)

    response = propose(day_two)

    assert response.status_code == 422
    assert response.json()["error"]["message"] == OUTSIDE
    assert drafts(day_two) == []
    assert day_two.events()[0]["title"] == "Marketing push"


@pytest.mark.parametrize(
    ("day", "effect", "cards"),
    [
        (2, "pull_cards", []),  # the seeded event names ID-107, ID-108, ID-106: not in this game
        (3, "block_top_card", [6]),  # card 6 is the most valuable card in Development
        (4, "none", []),
        (7, "emergency_card", [EMERGENCY_NUMBER]),
    ],
)
def test_the_affected_cards_follow_the_effect_of_the_day(
    client: TestClient, db: Session, dice: list[int], use_llm, day: int, effect: str, cards: list
):
    game = new_game(client, db, emergency=True)
    dice.append(6)
    game.roll("analysis")
    game.spend(6, "analysis", 2)
    game.move(6, "development")
    for _ in range(day - 1):
        game.next_day()
    llm = use_llm(tool_reply("submit_event", {**EVENT, "action": effect, "cards": cards}))

    response = propose(game)

    assert response.status_code == 201, response.text
    assert response.json()["affected"][0]["cards"] == cards
    assert (
        f"Allowed actions (the only effect the event may have): {effect}"
        in (llm.requests[0]["messages"][0]["content"])
    )


def test_events_are_proposed_only_while_the_game_runs(client: TestClient, db, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    lobby = new_game(client, db, start=False)
    assert propose(lobby).status_code == 409


def test_an_approved_proposal_gives_the_scheduled_event_its_edited_text(day_two: Game, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    draft_id = propose(day_two).json()["draft_id"]

    approved = review(
        day_two,
        draft_id,
        approve=True,
        title="Big customer call",
        description="The customer wants card 1 today.",
    )

    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert json.loads(approved.json()["content"])["title"] == "Big customer call"
    [event] = day_two.events()
    assert (event["title"], event["description"]) == (
        "Big customer call",
        "The customer wants card 1 today.",
    )
    assert event["status"] == "proposed"  # the facilitator still applies it herself
    url = f"/v1/sessions/{day_two.session_id}/events/{event['id']}/apply"
    assert day_two.client.post(url, headers=day_two.facilitator).status_code == 200
    assert day_two.card(1)["stage"] == "analysis"  # the scenario's effect, as announced


def test_an_approved_proposal_without_edits_uses_the_ai_text(day_two: Game, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    draft_id = propose(day_two).json()["draft_id"]

    assert review(day_two, draft_id, approve=True).status_code == 200

    assert day_two.events()[0]["title"] == EVENT["title"]


def test_a_rejected_proposal_changes_nothing(day_two: Game, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    draft_id = propose(day_two).json()["draft_id"]

    assert review(day_two, draft_id, approve=False).json()["status"] == "rejected"

    assert day_two.events()[0]["title"] == "Marketing push"


def test_a_proposal_for_a_decided_event_cannot_be_approved(day_two: Game, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    draft_id = propose(day_two).json()["draft_id"]
    day_two.dismiss_events()

    response = review(day_two, draft_id, approve=True)

    assert response.status_code == 409
    assert response.json()["error"]["message"] == "The event is already dismissed"


# --------------------------------------------------------------------------- effect of an own event


def event_effect(game: Game, text: str = "Our testers are at a conference: no testing today"):
    url = f"/v1/sessions/{game.session_id}/assistant/event-effect"
    return game.client.post(url, json={"text": text}, headers=game.facilitator)


SKIP_TESTING = {
    "title": "Testers at a conference",
    "description": "The testers are away today: the Testing die is not rolled.",
    "effect": "skip_roll",
    "stage": "testing",
    "reason": "'no testing today' means no Testing roll.",
}


def test_the_ai_turns_the_text_into_an_effect_and_creates_nothing(
    client: TestClient, game, use_llm
):
    llm = use_llm(tool_reply("submit_event_effect", {**SKIP_TESTING, "amount": 2}))

    response = event_effect(game)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "title": "Testers at a conference",
        "description": "The testers are away today: the Testing die is not rolled.",
        "effect": "skip_roll",
        "stage": "testing",
        "amount": None,  # a parameter the effect does not use is dropped
        "points": None,
        "effect_text": "The Testing die is not rolled today",
        "reason": "'no testing today' means no Testing roll.",
        "model": "claude-test",
    }
    request = llm.requests[0]
    assert request["model"] == get_settings().assistant_fast_model
    assert [tool["name"] for tool in request["tools"]] == ["submit_event_effect"]
    prompt = request["messages"][0]["content"]
    assert '"Our testers are at a conference: no testing today"' in prompt
    assert "day 1 of 8" in prompt
    assert game.events() == []  # only a proposal: the facilitator adds the event herself


def test_a_proposed_effect_gets_its_defaults_and_can_be_added_as_an_event(game, use_llm):
    answer = {**SKIP_TESTING, "effect": "block_top_card", "stage": None, "points": 2}
    use_llm(tool_reply("submit_event_effect", answer))

    proposal = event_effect(game, "A server outage blocks a card until 2 points").json()

    assert (proposal["effect"], proposal["stage"], proposal["amount"], proposal["points"]) == (
        "block_top_card",
        "development",
        1,
        2,
    )
    created = game.client.post(
        f"/v1/sessions/{game.session_id}/events",
        json={
            "title": proposal["title"],
            "description": proposal["description"],
            "effect": proposal["effect"],
            "stage": proposal["stage"],
            "amount": proposal["amount"],
            "points": proposal["points"],
            "from_ai": True,
        },
        headers=game.facilitator,
    )
    assert created.status_code == 201, created.text
    assert created.json()["effect_text"] == proposal["effect_text"]
    assert created.json()["source"] == "ai"


def test_an_effect_with_wrong_parameters_is_repaired_once(game, use_llm):
    llm = use_llm(
        tool_reply("submit_event_effect", {**SKIP_TESTING, "effect": "roll_modifier"}),
        tool_reply(
            "submit_event_effect",
            {**SKIP_TESTING, "effect": "roll_modifier", "points": -1},
            "tu_2",
        ),
    )

    response = event_effect(game, "Testers are sick: -1")

    assert response.status_code == 200, response.text
    assert response.json()["effect_text"] == "Testing rolls give 1 point fewer today"
    repair = llm.requests[1]["messages"][-1]["content"][0]
    assert repair["type"] == "tool_result"
    assert "A roll changes by -3 to +3 points, not 0" in repair["content"]


@pytest.mark.parametrize(
    "wrong",
    [{"effect": "emergency_card"}, {"effect": "skip_roll", "stage": None}],
    ids=["outside-catalogue", "missing-stage"],
)
def test_an_effect_that_stays_outside_the_catalogue_is_refused(game, use_llm, wrong: dict):
    answer = tool_reply("submit_event_effect", {**SKIP_TESTING, **wrong})
    use_llm(answer, answer)

    response = event_effect(game)

    assert response.status_code == 422
    assert response.json()["error"]["message"] == (
        "The AI could not turn the text into an allowed effect; choose it in the form"
    )


def test_the_effect_needs_the_opt_in_and_a_running_game(client: TestClient, db, use_llm):
    use_llm(tool_reply("submit_event_effect", SKIP_TESTING))
    without_opt_in = new_game(client, db)
    other = register_facilitator(client, "lobby@x.com")
    lobby = client.post(
        "/v1/sessions", json={"name": "Lobby", "ai_free_text": True}, headers=other
    ).json()

    refused = event_effect(without_opt_in)
    not_running = client.post(
        f"/v1/sessions/{lobby['id']}/assistant/event-effect", json={"text": "x"}, headers=other
    )

    assert refused.status_code == 409
    assert refused.json()["error"]["message"] == FREE_TEXT_OFF
    assert not_running.status_code == 409
    assert not_running.json()["error"]["message"] == (
        "Events can be added only while the game is running"
    )


def test_the_effect_without_a_key_answers_503_and_checks_the_text(game, use_llm):
    assert event_effect(game).json()["error"]["code"] == "assistant_disabled"
    use_llm()
    assert event_effect(game, "").status_code == 422
    assert event_effect(game, "x" * 2001).status_code == 422
    stranger = register_facilitator(game.client, "other@x.com")
    url = f"/v1/sessions/{game.session_id}/assistant/event-effect"
    assert game.client.post(url, json={"text": "a"}, headers=stranger).status_code == 403


# --------------------------------------------------------------------------- retrospective


def retro(game: Game, team_id: str | None = None):
    url = f"/v1/sessions/{game.session_id}/assistant/retro"
    return game.client.post(
        url, json={"team_id": team_id or game.team_id}, headers=game.facilitator
    )


def retro_answer(summary: str) -> dict[str, Any]:
    return {
        "summary": summary,
        "went_well": ["All five pulled cards started on day 1."],
        "to_improve": ["Card 6 is the most valuable; finish it first."],
        "experiments": ["Try a WIP limit of 2 in Analysis."],
    }


GOOD = "Alpha has 0 cards done on day 1."
TEMPLATE_SUMMARY = "Alpha has 0 cards done and earned 0."


def test_a_retro_draft_with_correct_numbers_comes_from_the_ai(client: TestClient, game, use_llm):
    llm = use_llm(tool_reply("submit_retro", retro_answer(GOOD)))
    response = retro(game)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["source"], body["fallback_reason"], body["model"]) == ("ai", None, "claude-test")
    assert body["verified"] is True
    assert body["unverified_numbers"] == []
    assert body["team_name"] == "Alpha"
    assert body["content"]["experiments"] == ["Try a WIP limit of 2 in Analysis."]
    request = llm.requests[0]
    assert request["tool_choice"] is None
    assert [tool["name"] for tool in request["tools"]] == ["submit_retro"]
    assert request["model"] == get_settings().assistant_fast_model  # answers within 10 s
    assert '"card_flow"' in request["messages"][0]["content"]
    assert "Anna" not in request["messages"][0]["content"]  # no player names go to the model


def test_a_number_that_stays_wrong_after_the_repair_blocks_the_draft(game, use_llm):
    wrong = retro_answer("Alpha finished 42 cards.")
    llm = use_llm(tool_reply("submit_retro", wrong), tool_reply("submit_retro", wrong, "tu_2"))
    body = retro(game).json()

    assert "42" in llm.requests[1]["messages"][-1]["content"][0]["content"]
    # US-23 AC2: the AI text is never shown; the template filled from the metrics is.
    assert body["source"] == "template"
    assert body["fallback_reason"].startswith("The AI draft was blocked: ")
    assert "42" in body["fallback_reason"]
    assert body["content"]["summary"] == TEMPLATE_SUMMARY
    assert "42" not in json.dumps(body["content"])
    assert (body["verified"], body["model"]) == (True, "template")
    [draft] = drafts(game)
    assert draft["model"] == "template"
    assert "42" not in draft["content"]


def test_a_list_sent_as_a_json_string_is_read_as_a_list(game, use_llm):
    """Smaller models sometimes quote a list argument; the answer still counts."""
    answer = retro_answer(GOOD)
    answer["went_well"] = json.dumps(answer["went_well"])
    use_llm(tool_reply("submit_retro", answer))
    body = retro(game).json()
    assert body["source"] == "ai"
    assert body["content"]["went_well"] == ["All five pulled cards started on day 1."]


def test_the_template_names_why_the_ai_answer_was_not_used(game, use_llm):
    broken = retro_answer(GOOD)
    broken["went_well"] = "not a list"
    use_llm(tool_reply("submit_retro", broken), tool_reply("submit_retro", broken, "tu_2"))
    body = retro(game).json()
    assert body["source"] == "template"
    assert body["fallback_reason"].startswith("The AI answer could not be used: went_well")


def test_no_repair_when_too_little_time_is_left(game, use_llm, monkeypatch):
    """A repair needs a second answer: when it could not arrive within the 10 s, the template is
    offered at once (US-23)."""
    monkeypatch.setattr("agilesim.assistant.service.REPAIR_SECONDS", 60.0)
    wrong = retro_answer("Alpha finished 42 cards.")
    llm = use_llm(tool_reply("submit_retro", wrong), tool_reply("submit_retro", wrong, "tu_2"))
    body = retro(game).json()

    assert len(llm.requests) == 1  # the first answer only
    assert body["source"] == "template"
    assert body["fallback_reason"].startswith("The AI draft was blocked: ")


def test_an_invented_number_fixed_after_the_repair_comes_from_the_ai(game, use_llm):
    use_llm(
        tool_reply("submit_retro", retro_answer("Alpha finished 42 cards.")),
        tool_reply("submit_retro", retro_answer("Alpha finished 0 cards."), "tu_2"),
    )
    body = retro(game).json()
    assert (body["source"], body["verified"]) == ("ai", True)


def test_without_a_key_the_retro_is_the_template(game):
    response = retro(game)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["source"], body["model"]) == ("template", "template")
    assert "not configured" in body["fallback_reason"]
    assert body["content"]["summary"] == TEMPLATE_SUMMARY
    assert body["content"]["to_improve"] == ["5 cards are still in progress on the board."]


def test_without_the_opt_in_the_template_still_names_the_team(client: TestClient, db: Session):
    game = new_game(client, db)  # ai_free_text off: the team is "Team 1" for the model

    body = retro(game).json()

    assert body["content"]["summary"] == TEMPLATE_SUMMARY
    assert body["team_name"] == "Alpha"


def test_a_failing_ai_gives_the_template(game, use_llm):
    use_llm(AssistantUnavailableError("The AI service did not answer, try again in a moment"))

    body = retro(game).json()

    assert body["source"] == "template"
    assert body["fallback_reason"] == "The AI service did not answer, try again in a moment"


def test_a_slow_ai_gives_the_template_after_the_timeout(client: TestClient, game, use_llm):
    settings = get_settings().model_copy(update={"assistant_retro_timeout_seconds": 0.05})
    app_of(client).dependency_overrides[get_settings] = lambda: settings

    def slow(_: dict[str, Any]) -> LlmReply:
        time.sleep(2.0)  # much longer than the timeout of this test
        return tool_reply("submit_retro", retro_answer(GOOD))

    use_llm(slow)
    started = time.monotonic()

    body = retro(game).json()

    assert time.monotonic() - started < 1.5  # the endpoint did not wait for the model
    assert body["source"] == "template"
    assert body["fallback_reason"] == "The AI did not answer within 0.05 s"
    assert body["content"]["summary"] == TEMPLATE_SUMMARY


def test_a_rate_limited_facilitator_gets_the_template(client: TestClient, game, use_llm):
    use_llm(tool_reply("submit_retro", retro_answer(GOOD)))
    limiter = RateLimiter(1, 600)
    app_of(client).dependency_overrides[get_rate_limiter] = lambda: limiter

    first = retro(game).json()
    second = retro(game).json()

    assert first["source"] == "ai"
    assert second["source"] == "template"
    assert "try again" in second["fallback_reason"]


def test_exactly_the_drafts_with_a_wrong_number_are_blocked(game, use_llm):
    """BA US-23 AC4: of 20 sample drafts, the 5 with a wrong number are blocked.

    The wrong numbers come in different wordings, among them the template's own ("N cards
    reached Done"), a day clause that covers the whole game, a number word and a rank; on day 1
    Alpha has 0 cards done, earned 0 and is ranked first.
    """
    wrong = {
        2: "Since day 1 Alpha finished 7 cards.",
        6: "4 cards reached Done.",
        9: "Revenue reached 999.",
        13: "Fifteen cards are done.",
        17: "Alpha is ranked third.",
    }
    steps: list[Step] = []
    for i in range(20):
        if i in wrong:
            bad = tool_reply("submit_retro", retro_answer(wrong[i]))
            steps += [bad, bad]  # still wrong after the repair
        else:
            steps.append(tool_reply("submit_retro", retro_answer(GOOD)))
    llm = use_llm(*steps)

    bodies = [retro(game).json() for _ in range(20)]

    blocked = {i for i, body in enumerate(bodies) if body["source"] == "template"}
    assert blocked == set(wrong)
    assert all(body["content"]["summary"] == GOOD for body in bodies if body["source"] == "ai")
    assert llm.steps == []  # one repair for each wrong draft, none for the others


def test_a_retro_needs_a_team_of_the_session_and_a_started_game(client: TestClient, game, use_llm):
    use_llm()
    assert retro(game, str(uuid.uuid4())).status_code == 404
    lobby_session = create_session(client, game.facilitator, "Group 2")
    lobby_team = create_team(client, game.facilitator, lobby_session["id"], "Beta")
    url = f"/v1/sessions/{lobby_session['id']}/assistant/retro"
    response = client.post(url, json={"team_id": lobby_team["id"]}, headers=game.facilitator)
    assert response.status_code == 409
    assert retro(game, lobby_team["id"]).status_code == 404  # a team of another session


def test_a_draft_is_approved_or_rejected_once(client: TestClient, game, use_llm):
    use_llm(tool_reply("submit_retro", retro_answer("Alpha has 0 cards done.")))
    draft_id = retro(game).json()["draft_id"]

    approved = review(game, draft_id, approve=True)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["reviewed_at"] is not None
    again = review(game, draft_id, approve=False)
    assert again.status_code == 409

    missing = f"/v1/sessions/{game.session_id}/assistant/drafts/{game.session_id}/review"
    assert client.post(missing, json={"approve": True}, headers=game.facilitator).status_code == 404


def edited(summary: str) -> dict[str, Any]:
    return {
        "summary": summary,
        "went_well": ["Every pulled card started."],
        "to_improve": [],
        "experiments": ["Finish card 6 first."],
    }


def test_an_edited_retro_is_checked_again(game):
    draft_id = retro(game).json()["draft_id"]  # the template, without a key

    wrong = review(game, draft_id, approve=True, content=edited("Alpha finished 7 cards."))
    right = review(game, draft_id, approve=True, content=edited("Alpha finished 0 cards."))

    assert wrong.status_code == 422
    assert wrong.json()["error"]["message"].startswith("These numbers do not match the game data")
    assert right.status_code == 200, right.text
    assert json.loads(right.json()["content"])["summary"] == "Alpha finished 0 cards."


def test_the_team_reads_only_the_approved_feedback(client: TestClient, game):
    approved_id = retro(game).json()["draft_id"]
    review(game, approved_id, approve=True, content=edited("Alpha finished 0 cards."))
    rejected_id = retro(game).json()["draft_id"]
    review(game, rejected_id, approve=False)
    retro(game)  # a draft still waiting for review
    url = f"/v1/teams/{game.team_id}/feedback"

    response = client.get(url, headers=game.player)

    assert response.status_code == 200, response.text
    [feedback] = response.json()
    assert feedback["draft_id"] == approved_id
    assert feedback["content"]["summary"] == "Alpha finished 0 cards."
    assert feedback["approved_at"] is not None
    session = client.get(f"/v1/sessions/{game.session_id}", headers=game.facilitator).json()
    waiting = join(client, session["join_code"], "Boris")  # not a player of Alpha
    assert client.get(url, headers=auth_header(waiting["access_token"])).status_code == 403
    assert client.get(url, headers=game.facilitator).status_code == 403
