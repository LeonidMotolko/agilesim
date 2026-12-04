"""The AI assistant endpoints with a scripted language model instead of the real one."""

import copy
import json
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
from agilesim.config import get_settings
from agilesim.core.errors import AssistantUnavailableError
from tests.api.conftest import create_session, create_team, register_facilitator
from tests.api.test_game import Game, new_game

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
    return new_game(client, db)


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
    assert {tool["name"] for tool in first["tools"]} >= {
        "get_game_overview",
        "get_team_metrics",
        "get_card_flow",
        "search_rules",
        "propose_event",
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

    for _ in range(2):  # day 3: the day-2 event is still waiting, the day-3 event is new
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


def test_the_assistant_can_propose_an_event_but_only_the_facilitator_applies_it(
    client: TestClient, game, use_llm
):
    use_llm(
        tool_reply(
            "propose_event",
            {"title": "Investor demo", "description": "Finish one card today for a demo."},
        ),
        text_reply("I proposed 'Investor demo'; apply it in the Events panel if you like it."),
    )
    body = chat(game, "Propose an event about focus").json()

    [created] = body["created_events"]
    assert created["source"] == "ai"
    assert created["status"] == "proposed"
    assert created["effect"] is None
    events = client.get(f"/v1/sessions/{game.session_id}/events", headers=game.facilitator).json()
    assert [(e["title"], e["status"]) for e in events] == [("Investor demo", "proposed")]

    url = f"/v1/sessions/{game.session_id}/events/{created['id']}/apply"
    applied = client.post(url, headers=game.facilitator)
    assert applied.status_code == 200
    assert applied.json()["status"] == "applied"


def test_an_event_cannot_be_proposed_before_the_game_starts(client: TestClient, db, use_llm):
    lobby = new_game(client, db, start=False)
    seen: list[tuple[dict, bool]] = []

    def answer(request: dict[str, Any]) -> LlmReply:
        seen.append(last_tool_result(request))
        return text_reply("The game has not started yet.")

    use_llm(tool_reply("propose_event", {"title": "X", "description": "Y"}), answer)
    body = chat(lobby, "Propose an event").json()
    assert seen[0][1] is True
    assert body["created_events"] == []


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
    session = create_session(client, other, "Other group")
    url = f"/v1/sessions/{session['id']}/assistant/chat"
    response = client.post(url, json={"message": "b"}, headers=other)
    assert response.status_code == 429
    assert "daily budget" in response.json()["error"]["message"]


# --------------------------------------------------------------------------- event proposal


def propose(game: Game, hint: str = ""):
    url = f"/v1/sessions/{game.session_id}/assistant/event-proposal"
    return game.client.post(url, json={"hint": hint}, headers=game.facilitator)


EVENT = {
    "title": "Customer on the phone",
    "description": "A key customer asks for a demo tomorrow: finish one card before you start "
    "a new one.",
    "reason": "Five cards are in Analysis and none is finished.",
}


def test_an_event_proposal_waits_for_the_facilitator(client: TestClient, game, use_llm):
    llm = use_llm(tool_reply("submit_event", EVENT))
    response = propose(game, "something about focus")

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["event"]["title"] == EVENT["title"]
    assert body["event"]["source"] == "ai"
    assert body["event"]["status"] == "proposed"
    assert body["reason"] == EVENT["reason"]
    request = llm.requests[0]
    assert request["model"] == get_settings().assistant_fast_model
    assert request["tool_choice"] is None  # asked for in the prompt, not forced
    assert [tool["name"] for tool in request["tools"]] == ["submit_event"]
    prompt = request["messages"][0]["content"]
    assert "something about focus" in prompt
    assert '"team": "Alpha"' in prompt

    drafts = client.get(
        f"/v1/sessions/{game.session_id}/assistant/drafts", headers=game.facilitator
    ).json()
    assert [(d["id"], d["kind"], d["status"]) for d in drafts] == [
        (body["draft_id"], "event", "draft")
    ]


def test_an_invalid_event_is_repaired_once(game, use_llm):
    llm = use_llm(
        tool_reply("submit_event", {**EVENT, "title": "x" * 100}),
        tool_reply("submit_event", EVENT, "tu_2"),
    )
    assert propose(game).status_code == 201
    repair = llm.requests[1]["messages"][-1]["content"][0]
    assert repair["type"] == "tool_result"
    assert "title" in repair["content"]


def test_an_answer_without_the_tool_is_repaired_once(game, use_llm):
    llm = use_llm(text_reply("Here is an idea..."), tool_reply("submit_event", EVENT))
    assert propose(game).status_code == 201
    assert "did not call submit_event" in llm.requests[1]["messages"][-1]["content"]


def test_an_answer_cut_off_at_the_token_limit_is_repaired(game, use_llm):
    cut = replace(tool_reply("submit_event", {"title": EVENT["title"]}), stop_reason="max_tokens")
    llm = use_llm(cut, tool_reply("submit_event", EVENT, "tu_2"))
    assert propose(game).status_code == 201
    assert "cut off" in llm.requests[1]["messages"][-1]["content"][0]["content"]


def test_an_event_that_stays_invalid_is_not_saved(client: TestClient, game, use_llm):
    use_llm(tool_reply("submit_event", {"title": "x"}), tool_reply("submit_event", {"title": "y"}))
    response = propose(game)
    assert response.status_code == 503
    events = client.get(f"/v1/sessions/{game.session_id}/events", headers=game.facilitator).json()
    assert events == []


def test_events_are_proposed_only_while_the_game_runs(client: TestClient, db, use_llm):
    use_llm(tool_reply("submit_event", EVENT))
    lobby = new_game(client, db, start=False)
    assert propose(lobby).status_code == 409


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
        "cited_numbers": [{"value": 5, "source": "in_progress"}],
    }


def test_a_retro_draft_with_correct_numbers_is_verified(client: TestClient, game, use_llm):
    llm = use_llm(tool_reply("submit_retro", retro_answer("Alpha has 0 cards done on day 1.")))
    response = retro(game)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["verified"] is True
    assert body["unverified_numbers"] == []
    assert body["team_name"] == "Alpha"
    assert body["content"]["experiments"] == ["Try a WIP limit of 2 in Analysis."]
    request = llm.requests[0]
    assert request["tool_choice"] is None
    assert [tool["name"] for tool in request["tools"]] == ["submit_retro"]
    assert request["model"] == get_settings().assistant_chat_model
    assert '"card_flow"' in request["messages"][0]["content"]
    assert "Anna" not in request["messages"][0]["content"]  # no player names go to the model


def test_an_invented_number_is_sent_back_and_reported_if_it_stays(game, use_llm):
    wrong = retro_answer("Alpha finished 42 cards.")
    llm = use_llm(tool_reply("submit_retro", wrong), tool_reply("submit_retro", wrong, "tu_2"))
    body = retro(game).json()

    assert "42" in llm.requests[1]["messages"][-1]["content"][0]["content"]
    assert body["verified"] is False
    assert body["unverified_numbers"] == [42.0]


def test_an_invented_number_fixed_after_the_repair_is_verified(game, use_llm):
    use_llm(
        tool_reply("submit_retro", retro_answer("Alpha finished 42 cards.")),
        tool_reply("submit_retro", retro_answer("Alpha finished 0 cards."), "tu_2"),
    )
    assert retro(game).json()["verified"] is True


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
    url = f"/v1/sessions/{game.session_id}/assistant/drafts/{draft_id}/review"

    approved = client.post(url, json={"approve": True}, headers=game.facilitator)
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["reviewed_at"] is not None
    again = client.post(url, json={"approve": False}, headers=game.facilitator)
    assert again.status_code == 409

    missing = f"/v1/sessions/{game.session_id}/assistant/drafts/{game.session_id}/review"
    assert client.post(missing, json={"approve": True}, headers=game.facilitator).status_code == 404
