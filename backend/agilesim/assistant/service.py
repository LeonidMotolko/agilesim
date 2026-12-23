"""The assistant's use cases: chat with tools, event proposal, card proposals and the
retrospective draft."""

import json
import logging
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from agilesim.assistant import prompts
from agilesim.assistant.checks import RateLimiter, check_claims
from agilesim.assistant.llm import LlmClient, LlmReply
from agilesim.assistant.tools import (
    MAX_EVENT_DESCRIPTION,
    MAX_EVENT_TITLE,
    TOOL_DEFINITIONS,
    TOOL_NAMES,
    SessionTools,
    affected_cards,
    event_library,
    playing_teams,
    restore_team_names,
)
from agilesim.config import Settings
from agilesim.core.errors import (
    AssistantDisabledError,
    AssistantUnavailableError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
    TooManyRequestsError,
)
from agilesim.db.enums import (
    AiDraftKind,
    AiDraftStatus,
    SessionStatus,
)
from agilesim.db.models import AiDraft, GameSession, Participant, ScenarioEvent, Team
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.rules.events import (
    EffectError,
    EffectParams,
    check_effect,
    effect_text,
    template_params,
)
from agilesim.schemas.assistant import (
    MAX_CARD_SQUARES,
    MAX_CARD_TITLE,
    MAX_CARD_VALUE,
    MAX_HISTORY,
    AffectedCards,
    AssistantStatusOut,
    CardsProposalOut,
    CardsRequest,
    ChatReply,
    ChatRequest,
    DraftOut,
    DraftReview,
    EventEffectOut,
    EventEffectRequest,
    EventProposalOut,
    EventProposalRequest,
    FeedbackOut,
    ProposedCard,
    ProposedCardWork,
    RetroContent,
    RetroDraftOut,
    TeamFeedbackOut,
    ToolUse,
)
from agilesim.services.events import EventService

logger = logging.getLogger("agilesim.assistant")

BUDGET_KEY = "all facilitators"
CHAT_MAX_TOKENS = 1024
# Room for the structured answer; a cut-off answer is detected and repaired (see _structured).
EVENT_MAX_TOKENS = 1000
RETRO_MAX_TOKENS = 1500
# A repair needs a second answer: tried only while this much of the 10 s is left (US-23).
REPAIR_SECONDS = 4.0
TEMPLATE_MODEL = "template"
FREE_TEXT_OFF = "Switch on 'Send my typed text to the AI' first"
EFFECT_OUTSIDE = "The AI could not turn the text into an allowed effect; choose it in the form"
# The retrospective draft waits for the AI in a worker thread, so it can stop waiting after
# assistant_retro_timeout_seconds (US-23) and offer the template text instead.
_RETRO_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="retro-draft")
# Card proposals: 30 cards of about 40 output tokens each, with room to spare; the fast model
# writes them in about 5 to 12 s. The facilitator waits at most CARDS_TIMEOUT_SECONDS, then gets
# the template set; a repair is tried only while CARDS_REPAIR_SECONDS of that time are left.
CARDS_MAX_TOKENS = 3000
CARDS_TIMEOUT_SECONDS = 25.0
CARDS_REPAIR_SECONDS = 10.0
_CARD_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="card-proposals")


class _EventAnswer(BaseModel):
    choice: str  # "library" or "own"
    library_code: str | None = None
    effect: str | None = None
    stage: str | None = None
    amount: int | None = None
    points: int | None = None
    title: str
    description: str
    reason: str


def _library_params(template: ScenarioEvent) -> EffectParams:
    return template_params(template.effect, template.effect_amount, template.effect_card_numbers)


class _EffectAnswer(BaseModel):
    title: str
    description: str
    effect: str
    stage: str | None = None
    amount: int | None = None
    points: int | None = None
    reason: str


class _CardsAnswer(BaseModel):
    # Each card is checked on its own (valid_cards): one broken card drops only itself.
    cards: list[Any]


def _cards(count: int) -> str:
    return f"{count} card" if count == 1 else f"{count} cards"


def template_retro(metrics: dict[str, Any]) -> RetroContent:
    """Retrospective feedback filled only from the metrics (US-23): offered when the AI is off,
    too slow, failed, or wrote numbers that do not match the data. Every number is a metric."""
    done = metrics.get("cards_done", 0)
    money = metrics.get("money_earned", 0)
    lead = metrics.get("avg_lead_time_days")
    blocked = metrics.get("blocked_cards") or []
    waiting = metrics.get("ready_to_move") or []
    in_progress = metrics.get("in_progress") or []
    # The team name as it is ("Team B", "Alpha"): no "Team" in front of it.
    summary = f"{metrics.get('team')} has {_cards(done)} done and earned {money}."
    if lead is not None:
        summary += f" The average Lead Time is {lead} days."
    went_well = [f"{_cards(done)} reached Done."] if done else []
    to_improve = []
    if in_progress:
        verb = "is" if len(in_progress) == 1 else "are"
        to_improve.append(f"{_cards(len(in_progress))} {verb} still in progress on the board.")
    if waiting:
        cards = ", ".join(str(item["card"]) for item in waiting)
        to_improve.append(f"Cards waiting in a ready column: {cards}.")
    if blocked:
        to_improve.append(f"Blocked cards: {', '.join(str(n) for n in blocked)}.")
    experiments = [
        "Finish and move the cards that are closest to Done before pulling new ones.",
        "Use help from another stage at half value where one column holds the work.",
    ]
    return RetroContent(
        summary=summary[:600],
        went_well=went_well[:4],
        to_improve=to_improve[:4],
        experiments=experiments,
    )


# Generic features of a small web product, for the template card set.
TEMPLATE_CARD_TITLES = (
    "User sign-up",
    "Login with e-mail",
    "Product search",
    "Shopping cart",
    "Online payment",
    "Order history",
    "Push notifications",
    "User profile page",
    "Admin dashboard",
    "Password reset",
    "Customer reviews",
    "Discount codes",
    "Mobile layout",
    "Invoice export",
    "Usage analytics",
    "Help centre",
    "Live chat support",
    "Referral programme",
    "Dark mode",
    "Data backup",
    "Two-factor login",
    "E-mail newsletter",
    "Wish list",
    "Delivery tracking",
    "Multi-language interface",
    "Subscription plans",
    "Social sharing",
    "Onboarding tour",
    "Feedback form",
    "Public API",
)


def template_cards(count: int) -> list[ProposedCard]:
    """A generic card set offered when the AI is off, rate-limited, too slow or failed: the same
    ``count`` cards every time, values 20 to 120 in steps of 5, work 1 to 6 squares per stage."""
    cards = []
    for index in range(min(count, len(TEMPLATE_CARD_TITLES))):
        cards.append(
            ProposedCard(
                title=TEMPLATE_CARD_TITLES[index],
                # 8 and 21 share no factor, so the first 21 cards all get different values.
                value=20 + (index * 8) % 21 * 5,
                work=ProposedCardWork(
                    analysis=1 + (index * 5) % 4,
                    development=1 + (index * 7 + 2) % 6,
                    testing=1 + (index * 3 + 1) % 5,
                ),
            )
        )
    return cards


def valid_cards(raw: list[Any], count: int) -> tuple[list[ProposedCard], int]:
    """The AI's cards that keep the card rules (``ProposedCard``), titles unique (any case), at
    most ``count``; and how many were dropped as invalid or repeated."""
    kept: list[ProposedCard] = []
    titles: set[str] = set()
    dropped = 0
    for item in raw:
        try:
            card = ProposedCard.model_validate(item)
        except ValidationError:
            dropped += 1
            continue
        if card.title.casefold() in titles:
            dropped += 1
            continue
        titles.add(card.title.casefold())
        kept.append(card)
    return kept[:count], dropped


@dataclass
class _Usage:
    """What one use case cost and did; written to the log as one line."""

    kind: str
    session_id: uuid.UUID
    models: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    tools: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)

    def add(self, reply: LlmReply) -> None:
        self.calls += 1
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        if reply.model and reply.model not in self.models:
            self.models.append(reply.model)

    def log(self, outcome: str, **extra: Any) -> None:
        logger.info(
            "assistant call",
            extra={
                "assistant_kind": self.kind,
                "session_id": str(self.session_id),
                "models": self.models,
                "llm_calls": self.calls,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "tools": self.tools,
                "latency_ms": round((time.monotonic() - self.started) * 1000),
                "outcome": outcome,
                "prompt_version": prompts.PROMPT_VERSION,
                **extra,
            },
        )


class AssistantService:
    def __init__(
        self,
        session: Session,
        settings: Settings,
        client: LlmClient | None,
        limiter: RateLimiter,
        budget: RateLimiter | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._client = client
        self._limiter = limiter
        self._budget = budget
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)

    # ------------------------------------------------------------------ status

    def status(self) -> AssistantStatusOut:
        enabled = self._client is not None
        return AssistantStatusOut(
            enabled=enabled,
            chat_model=self._settings.assistant_chat_model if enabled else None,
            fast_model=self._settings.assistant_fast_model if enabled else None,
            tools=TOOL_NAMES,
        )

    # ------------------------------------------------------------------ chat with tools

    def chat(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: ChatRequest
    ) -> ChatReply:
        game = self._owned(session_id, facilitator_id)
        if not game.ai_free_text:
            # US-23 AC1: the facilitator's own text goes to the AI only when she switches it on.
            raise ConflictError(FREE_TEXT_OFF)
        client = self._ready(facilitator_id)
        tools = SessionTools(self._session, game, facilitator_id)
        usage = _Usage("chat", game.id)
        messages: list[dict[str, Any]] = [
            {"role": m.role, "content": m.content} for m in body.history[-MAX_HISTORY:]
        ]
        # The API needs the conversation to start with the user.
        while messages and messages[0]["role"] != "user":
            messages.pop(0)
        messages.append({"role": "user", "content": body.message})
        system = f"{prompts.SYSTEM_PROMPT}\nCurrent session: {game.name} (day {game.current_day})."
        used: list[ToolUse] = []
        reply_text = ""
        model = self._settings.assistant_chat_model
        rounds = self._settings.assistant_max_tool_rounds
        try:
            for round_number in range(rounds + 1):
                last_round = round_number == rounds
                reply = client.complete(
                    model=model,
                    system=system,
                    messages=messages,
                    tools=TOOL_DEFINITIONS,
                    max_tokens=CHAT_MAX_TOKENS,
                    # After the last allowed tool round the model must answer with what it has.
                    tool_choice={"type": "none"} if last_round else None,
                )
                usage.add(reply)
                if not reply.tool_calls or last_round:
                    reply_text = reply.text
                    break
                messages.append({"role": "assistant", "content": reply.content})
                results = []
                for call in reply.tool_calls:
                    output, is_error = tools.run(call.name, call.arguments)
                    usage.tools.append(call.name)
                    used.append(
                        ToolUse(name=call.name, arguments=call.arguments, is_error=is_error)
                    )
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": call.id,
                            "content": output,
                            "is_error": is_error,
                        }
                    )
                messages.append({"role": "user", "content": results})
        except AssistantUnavailableError:
            self._session.rollback()
            usage.log("llm_error")
            raise
        self._session.commit()
        created = [EventService.out_of(event) for event in tools.created_events]
        usage.log("ok", created_events=len(created))
        return ChatReply(
            reply=reply_text or "I could not produce an answer. Please rephrase the question.",
            tools_used=used,
            created_events=created,
            model=usage.models[-1] if usage.models else model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
        )

    # ------------------------------------------------------------------ event proposal

    def _target_teams(self, game: GameSession, team_ids: list[uuid.UUID] | None) -> list[Team]:
        """The teams an event would hit: the chosen ones, or every team still playing. In the
        lobby an event for all teams can be planned before the first team is there."""
        teams = self._teams.list_for_session(game.id)
        if team_ids:
            by_id = {team.id: team for team in teams}
            unknown = [team_id for team_id in team_ids if team_id not in by_id]
            if unknown:
                raise NotFoundError("Team not found in this session")
            chosen = [by_id[team_id] for team_id in dict.fromkeys(team_ids)]
            if not playing_teams(chosen):
                raise ConflictError("The chosen teams have finished the game")
            return playing_teams(chosen)
        playing = playing_teams(teams)
        if not playing and game.status is SessionStatus.RUNNING:
            raise ConflictError("No team is still playing")
        return playing

    def propose_event(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventProposalRequest
    ) -> EventProposalOut:
        """Propose one event for the chosen teams (US-24, after the supervisor's feedback of
        12 December): one event of the session's library (the scenario's event cards, usable on
        any day) or an own event with one effect of the catalogue, worded for the boards.

        There is no day schedule: the AI picks what fits the data. Its choice is checked against
        the library codes and ``check_effect``; anything else is repaired once and then discards
        the draft (422). The affected cards are computed by the system, not by the model.
        In the lobby there are no boards yet, so the AI gets the library and the settings and
        proposes an event to plan; no affected cards are named.
        Nothing changes in the game: the proposal is a draft; the facilitator triggers the
        event herself (POST /sessions/{id}/events with the proposal's fields) or drops it, and
        records her decision with ``review_draft``.
        """
        game = self._owned(session_id, facilitator_id)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        lobby = game.status is SessionStatus.LOBBY
        if not lobby and game.status is not SessionStatus.RUNNING:
            raise ConflictError("The game is over")
        teams = self._target_teams(game, body.team_ids)
        library = {template.code: template for template in event_library(self._session, game)}
        client = self._ready(facilitator_id)
        # Without the opt-in nothing the facilitator typed goes to the model (US-23 AC1): team
        # labels instead of names, no session name, own events by their effect only, card
        # numbers without titles (SessionTools, neutral mode).
        neutral = not game.ai_free_text
        tools = SessionTools(self._session, game, facilitator_id, neutral=neutral)
        labels = tools.team_labels()
        names = tools.label_names()
        library_affected = {
            code: []
            if lobby
            else affected_cards(self._session, game, _library_params(template), teams)
            for code, template in library.items()
        }
        facts = {
            "overview": tools.overview(),
            "teams": [tools.team_metrics(team) for team in teams],
        }
        hint = body.hint.strip() if game.ai_free_text else ""
        prompt = prompts.EVENT_PROPOSAL_TEMPLATE.format(
            days=game.total_days,
            moment=prompts.EVENT_MOMENT_LOBBY if lobby else prompts.EVENT_MOMENT_RUNNING,
            teams=json.dumps(
                {tools.team_label(team): team.current_day for team in teams}, ensure_ascii=False
            ),
            library=json.dumps(
                [
                    {
                        "code": template.code,
                        "title": template.title,
                        "description": template.description,
                        "effect": effect_text(_library_params(template)),
                        "affected_cards": {
                            labels.get(team.id, team.name): numbers
                            for team, numbers in library_affected[template.code]
                        },
                    }
                    for template in library.values()
                ],
                ensure_ascii=False,
            ),
            facts=json.dumps(facts, ensure_ascii=False),
            hint=hint or "(none)",
        )
        self._session.commit()  # no transaction stays open while the AI answers (A14)
        usage = _Usage("event_proposal", game.id)
        model = self._settings.assistant_fast_model
        outside = False
        chosen: list[EffectParams] = []

        def check(answer: _EventAnswer) -> str | None:
            nonlocal outside
            outside = False
            chosen.clear()
            if not answer.title.strip() or len(answer.title) > MAX_EVENT_TITLE:
                return f"the title must have 1 to {MAX_EVENT_TITLE} characters"
            if not answer.description.strip() or len(answer.description) > MAX_EVENT_DESCRIPTION:
                return f"the description must have 1 to {MAX_EVENT_DESCRIPTION} characters"
            choice = answer.choice.strip()
            if choice == "library":
                template = library.get((answer.library_code or "").strip())
                if template is None:
                    outside = True
                    return f"the library_code must be one of: {', '.join(library) or '(none)'}"
                chosen.append(_library_params(template))
                return None
            if choice == "own":
                try:
                    params = check_effect(
                        (answer.effect or "").strip(), answer.stage, answer.amount, answer.points
                    )
                except EffectError as exc:
                    outside = True
                    return str(exc)
                chosen.append(params)
                return None
            outside = True
            return "the choice must be library or own"

        try:
            answer, reply = self._structured(
                client, usage, model, prompt, prompts.SUBMIT_EVENT_TOOL, _EventAnswer, check
            )
        except AssistantUnavailableError as exc:
            if outside:
                raise RuleViolationError(
                    "The AI proposed an event outside the library and the catalogue; the draft "
                    "was discarded"
                ) from exc
            raise
        params = chosen[0]
        kind: Literal["library", "own"] = "library" if answer.choice.strip() == "library" else "own"
        library_code = (answer.library_code or "").strip() if kind == "library" else None
        if names:
            # The facilitator reads the real team names where the model wrote "Team 1".
            answer = answer.model_copy(
                update={
                    "title": restore_team_names(answer.title, names),
                    "description": restore_team_names(answer.description, names),
                    "reason": restore_team_names(answer.reason, names),
                }
            )
        title = answer.title.strip()
        description = answer.description.strip()
        reason = answer.reason.strip()
        affected = (
            library_affected[library_code]
            if library_code is not None
            else []
            if lobby
            else affected_cards(self._session, game, params, teams)
        )
        own = kind == "own"
        content = {
            "kind": kind,
            "library_code": library_code,
            "title": title,
            "description": description,
            "effect": params.effect.value,
            "stage": params.stage if own else None,
            "amount": params.amount if own else None,
            "points": params.points if own else None,
            "team_ids": [str(team.id) for team in teams],
            "reason": reason,
        }
        draft = AiDraft(
            session_id=game.id,
            kind=AiDraftKind.EVENT,
            prompt=prompt,
            content=json.dumps(content, ensure_ascii=False),
            model=reply.model or model,
        )
        self._session.add(draft)
        self._session.flush()
        self._session.refresh(draft)  # reads created_at, set by the database
        self._session.commit()
        usage.log("ok", event_kind=kind, effect=params.effect.value)
        return EventProposalOut(
            kind=kind,
            library_code=library_code,
            title=title,
            description=description,
            effect=params.effect.value,
            stage=params.stage if own else None,
            amount=params.amount if own else None,
            points=params.points if own else None,
            effect_text=effect_text(params),
            team_ids=[team.id for team in teams],
            affected=[
                AffectedCards(team_id=team.id, team_name=team.name, cards=numbers)
                for team, numbers in affected
            ],
            reason=reason,
            draft_id=draft.id,
            model=draft.model,
        )

    # ------------------------------------------------------------------ effect of an own event

    def event_effect(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventEffectRequest
    ) -> EventEffectOut:
        """Turn the facilitator's text of an own event into an enforceable effect (US-24
        extension after the supervisor's feedback).

        The fast model answers through ``submit_event_effect``; the answer is checked like the
        event form (``check_effect``) and repaired once. Only a proposal: nothing is created,
        the facilitator reviews the fields in the form, adds the event and applies it.
        """
        game = self._owned(session_id, facilitator_id)
        if not game.ai_free_text:
            # US-23 AC1: the text is the facilitator's own, it goes to the AI only with her opt-in.
            raise ConflictError(FREE_TEXT_OFF)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status not in (SessionStatus.LOBBY, SessionStatus.RUNNING):
            raise ConflictError("The game is over")
        client = self._ready(facilitator_id)
        prompt = prompts.EVENT_EFFECT_TEMPLATE.format(
            days=game.total_days,
            text=json.dumps(body.text.strip(), ensure_ascii=False),
        )
        session_key = game.id
        self._session.commit()  # no transaction stays open while the AI answers (A14)
        usage = _Usage("event_effect", session_key)
        model = self._settings.assistant_fast_model
        checked: list[EffectParams] = []
        rejected = False

        def check(answer: _EffectAnswer) -> str | None:
            nonlocal rejected
            rejected = True
            checked.clear()
            if not answer.title.strip() or len(answer.title) > MAX_EVENT_TITLE:
                return f"the title must have 1 to {MAX_EVENT_TITLE} characters"
            if not answer.description.strip() or len(answer.description) > MAX_EVENT_DESCRIPTION:
                return f"the description must have 1 to {MAX_EVENT_DESCRIPTION} characters"
            try:
                params = check_effect(
                    answer.effect.strip(), answer.stage, answer.amount, answer.points
                )
            except EffectError as exc:
                return str(exc)
            rejected = False
            checked.append(params)
            return None

        try:
            answer, reply = self._structured(
                client, usage, model, prompt, prompts.SUBMIT_EVENT_EFFECT_TOOL, _EffectAnswer, check
            )
        except AssistantUnavailableError as exc:
            if rejected:
                raise RuleViolationError(EFFECT_OUTSIDE) from exc
            raise
        params = checked[0]
        usage.log("ok", effect=params.effect.value)
        return EventEffectOut(
            title=answer.title.strip(),
            description=answer.description.strip(),
            effect=params.effect.value,
            stage=params.stage,
            amount=params.amount,
            points=params.points,
            effect_text=effect_text(params),
            reason=answer.reason.strip(),
            model=reply.model or model,
        )

    # ------------------------------------------------------------------ card proposals

    def propose_cards(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: CardsRequest
    ) -> CardsProposalOut:
        """Backlog cards written from the facilitator's instruction (supervisor's feedback of
        12 December): proposals only, nothing is saved.

        The instruction is her typed text; it goes to the fast model because she pressed
        "Generate" in a dialog that says so (an explicit request, like the effect of an own
        event), and nothing else of the session is sent: no session, team or player names, no
        game data. The model answers through ``submit_cards``; every card is checked like the
        card body (``ProposedCard``) and an invalid or repeated card is dropped. When no card is
        valid the answer is repaired once. When the AI is off, rate-limited, slower than
        ``CARDS_TIMEOUT_SECONDS`` or fails, the template set is offered with the reason.
        The facilitator saves the cards she accepts with POST /sessions/{id}/cards/bulk.
        """
        game = self._owned(session_id, facilitator_id)
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The game is over")
        try:
            client = self._ready(facilitator_id)
        except AssistantDisabledError:
            return _template_proposal(
                body.count, "The AI assistant is not configured; generic cards are shown"
            )
        except TooManyRequestsError as exc:
            return _template_proposal(body.count, str(exc))
        prompt = prompts.CARDS_TEMPLATE.format(
            count=body.count,
            instruction=json.dumps(body.instruction, ensure_ascii=False),
            title_max=MAX_CARD_TITLE,
            value_max=MAX_CARD_VALUE,
            squares_max=MAX_CARD_SQUARES,
        )
        session_key = game.id
        self._session.commit()  # no transaction stays open while the AI answers (A14)
        usage = _Usage("cards", session_key)
        model = self._settings.assistant_fast_model
        kept: list[ProposedCard] = []
        dropped = [0]

        def check(answer: _CardsAnswer) -> str | None:
            cards, dropped[0] = valid_cards(answer.cards, body.count)
            kept[:] = cards
            if not cards:
                return (
                    f"no card kept the rules: a title of 1 to {MAX_CARD_TITLE} characters, a "
                    f"value of 0 to {MAX_CARD_VALUE}, and 0 to {MAX_CARD_SQUARES} squares per "
                    "stage with at least one above 0"
                )
            return None

        timeout = CARDS_TIMEOUT_SECONDS
        future = _CARD_WORKERS.submit(
            self._structured,
            client,
            usage,
            model,
            prompt,
            prompts.SUBMIT_CARDS_TOOL,
            _CardsAnswer,
            check,
            max_tokens=CARDS_MAX_TOKENS,
            repair_until=time.monotonic() + timeout - CARDS_REPAIR_SECONDS,
        )
        try:
            _, reply = future.result(timeout=timeout)
        except FutureTimeoutError:
            usage.log("timeout")
            return _template_proposal(body.count, f"The AI did not answer within {timeout:g} s")
        except AssistantUnavailableError as exc:
            return _template_proposal(body.count, str(exc))
        usage.log("ok", cards=len(kept), dropped=dropped[0])
        return CardsProposalOut(
            cards=list(kept), source="ai", dropped=dropped[0], model=reply.model or model
        )

    # ------------------------------------------------------------------ retrospective draft

    def _retro_facts(self, tools: SessionTools, team: Any) -> dict[str, Any]:
        metrics = tools.team_metrics(team)
        # The template names this count, so an edited template passes the number check.
        metrics["in_progress_count"] = len(metrics.get("in_progress") or [])
        overview = {
            key: value
            for key, value in tools.overview().items()
            if key in ("day", "days", "wip_limits_enabled", "wip_limits", "events")
        }
        # The effect sentences hold rule numbers (cards, points), not team data: left out, so
        # they do not widen the numbers the retrospective may cite.
        overview["events"] = [
            {key: value for key, value in event.items() if key != "effect"}
            for event in overview.get("events") or []
        ]
        return {
            "metrics": metrics,
            "card_flow": tools.card_flow(team)["cards"],
            "overview": overview,
        }

    def retro_draft(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, team_id: uuid.UUID
    ) -> RetroDraftOut:
        """A retrospective draft for one team (US-23), never published before approval.

        The AI gets the team's metrics, card flow (card numbers, scenario titles, values, days)
        and the session overview. Without the opt-in the team is "Team N" and the facilitator's
        own events are told by their effect only (SessionTools, neutral mode); the real name is
        put back into the draft. When the AI does not answer within
        ``assistant_retro_timeout_seconds``, fails, is not configured, or still writes a number
        that does not match the data after one repair, the draft is a template text filled from
        the metrics instead, and the reason is reported.
        """
        game = self._owned(session_id, facilitator_id)
        if game.status is SessionStatus.LOBBY:
            raise ConflictError("A retrospective needs a started game")
        team = self._teams.get(team_id)
        if team is None or team.session_id != game.id:
            raise NotFoundError("Team not found in this session")
        tools = SessionTools(self._session, game, facilitator_id, neutral=not game.ai_free_text)
        facts = self._retro_facts(tools, team)
        names = tools.label_names()
        prompt = prompts.RETRO_FEEDBACK_TEMPLATE.format(
            team=tools.team_label(team),
            day=team.current_day,
            days=game.total_days,
            facts=json.dumps(facts, ensure_ascii=False),
        )
        content: RetroContent | None = None
        model = TEMPLATE_MODEL
        reason: str | None = None
        try:
            client = self._ready(facilitator_id)
        except AssistantDisabledError:
            client, reason = None, "The AI assistant is not configured; the template text is shown"
        except TooManyRequestsError as exc:
            client, reason = None, str(exc)
        if client is not None:
            team_name, session_key = team.name, game.id
            self._session.commit()  # no transaction stays open while the AI answers (A14)
            usage = _Usage("retro_draft", session_key)
            mismatches: list[str] = []

            def check(answer: RetroContent) -> str | None:
                problems = check_claims(_retro_texts(answer), facts)
                mismatches[:] = [problem.reason for problem in problems]
                if problems:
                    return "these numbers do not match the data: " + "; ".join(mismatches)
                return None

            # The fast model: the chat model needs about 15-20 s for a draft, more than the 10 s
            # the facilitator waits (US-23).
            future = _RETRO_WORKERS.submit(
                self._structured,
                client,
                usage,
                self._settings.assistant_fast_model,
                prompt,
                prompts.SUBMIT_RETRO_TOOL,
                RetroContent,
                check,
                repair_until=time.monotonic()
                + self._settings.assistant_retro_timeout_seconds
                - REPAIR_SECONDS,
            )
            try:
                content, reply = future.result(
                    timeout=self._settings.assistant_retro_timeout_seconds
                )
                model = reply.model or self._settings.assistant_fast_model
            except FutureTimeoutError:
                seconds = self._settings.assistant_retro_timeout_seconds
                reason = f"The AI did not answer within {seconds:g} s"
                usage.log("timeout")
            except AssistantUnavailableError as exc:
                if mismatches:
                    # US-23 AC2/AC4: a draft whose numbers do not match is blocked.
                    reason = "The AI draft was blocked: " + "; ".join(mismatches)
                else:
                    reason = str(exc)
            team = self._teams.get(team_id) or team
            logger.info("retro draft for %s: %s", team_name, reason or "ai")
        if content is None:
            content = template_retro(facts["metrics"])
            model = TEMPLATE_MODEL
        content = _restore_retro(content, names)
        draft = AiDraft(
            session_id=game.id,
            team_id=team.id,
            kind=AiDraftKind.RETRO_FEEDBACK,
            prompt=prompt,
            content=content.model_dump_json(),
            model=model,
            # The day the players will see on the feedback block (0018), read after the AI
            # answered: the team may have closed a day while the facilitator waited.
            team_day=team.current_day,
        )
        self._session.add(draft)
        self._session.flush()
        self._session.refresh(draft)  # reads created_at, set by the database
        self._session.commit()
        return RetroDraftOut(
            draft_id=draft.id,
            team_id=team.id,
            team_name=team.name,
            content=content,
            verified=True,
            unverified_numbers=[],
            model=draft.model,
            source="template" if model == TEMPLATE_MODEL else "ai",
            fallback_reason=reason,
        )

    # ------------------------------------------------------------------ drafts

    def list_drafts(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> list[DraftOut]:
        game = self._owned(session_id, facilitator_id)
        drafts = self._session.scalars(
            sa.select(AiDraft)
            .where(AiDraft.session_id == game.id)
            .order_by(AiDraft.created_at.desc())
        )
        return [_draft_out(d) for d in drafts]

    def review_draft(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        draft_id: uuid.UUID,
        review: DraftReview | bool,
    ) -> DraftOut:
        """Approve (possibly edited) or reject a draft (US-23, US-24).

        An edited retrospective is checked against the game data again. An event draft records
        the facilitator's decision on the proposal and keeps her edited wording; it changes no
        board: she triggers the event herself with POST /sessions/{id}/events (no event waits
        and nothing locks the game any more).
        """
        body = review if isinstance(review, DraftReview) else DraftReview(approve=review)
        game = self._owned(session_id, facilitator_id)
        draft = self._session.get(AiDraft, draft_id)
        if draft is None or draft.session_id != game.id:
            raise NotFoundError("Draft not found")
        if draft.status is not AiDraftStatus.DRAFT:
            raise ConflictError(f"The draft is already {draft.status.value}")
        if body.approve and draft.kind is AiDraftKind.RETRO_FEEDBACK and body.content:
            team = self._teams.get(draft.team_id) if draft.team_id else None
            if team is not None:
                tools = SessionTools(self._session, game, facilitator_id)
                problems = check_claims(_retro_texts(body.content), self._retro_facts(tools, team))
                if problems:
                    raise RuleViolationError(
                        "These numbers do not match the game data: "
                        + "; ".join(problem.reason for problem in problems)
                    )
            draft.content = body.content.model_dump_json()
        if body.approve and draft.kind is AiDraftKind.EVENT:
            data = json.loads(draft.content)
            data.update(
                title=(body.title or data["title"]).strip()[:120],
                description=(body.description or data["description"]).strip()[:2000],
            )
            draft.content = json.dumps(data, ensure_ascii=False)
        draft.status = AiDraftStatus.APPROVED if body.approve else AiDraftStatus.REJECTED
        draft.reviewed_by = facilitator_id
        draft.reviewed_at = datetime.now(UTC)
        self._session.commit()
        logger.info(
            "assistant draft reviewed",
            extra={"draft_kind": draft.kind.value, "outcome": draft.status.value},
        )
        return _draft_out(draft)

    def team_feedback(self, team_id: uuid.UUID, participant_id: uuid.UUID) -> list[FeedbackOut]:
        """The approved retrospective feedback of the player's own team (US-23), newest first."""
        participant = self._session.get(Participant, participant_id)
        if participant is None or participant.team_id != team_id:
            raise ForbiddenError("You are not a player of this team")
        return self._published([team_id]).get(team_id, [])

    def session_feedback(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> list[TeamFeedbackOut]:
        """The feedback published to every team of the session, for the facilitator's history:
        each team (in the order they were added) with its approved feedback, newest first."""
        game = self._owned(session_id, facilitator_id)
        teams = self._teams.list_for_session(game.id)
        published = self._published([team.id for team in teams])
        return [
            TeamFeedbackOut(team_id=team.id, team_name=team.name, items=published.get(team.id, []))
            for team in teams
        ]

    def _published(self, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[FeedbackOut]]:
        """The approved retrospectives of the teams, newest first, numbered per team in the
        order they were approved (1 = the team's first; a tie goes to the earlier draft)."""
        if not team_ids:
            return {}
        drafts = self._session.scalars(
            sa.select(AiDraft)
            .where(
                AiDraft.team_id.in_(team_ids),
                AiDraft.kind == AiDraftKind.RETRO_FEEDBACK,
                AiDraft.status == AiDraftStatus.APPROVED,
            )
            .order_by(AiDraft.reviewed_at, AiDraft.created_at, AiDraft.id)
        )
        published: dict[uuid.UUID, list[FeedbackOut]] = {}
        for draft in drafts:
            if draft.team_id is None:  # cannot happen: filtered on the team above
                continue
            items = published.setdefault(draft.team_id, [])
            items.append(
                FeedbackOut(
                    draft_id=draft.id,
                    number=len(items) + 1,
                    team_day=draft.team_day,
                    created_at=draft.created_at,
                    content=RetroContent.model_validate_json(draft.content),
                    approved_at=draft.reviewed_at,
                )
            )
        return {team_id: items[::-1] for team_id, items in published.items()}

    # ------------------------------------------------------------------ helpers

    def _owned(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def _ready(self, facilitator_id: uuid.UUID) -> LlmClient:
        if self._client is None:
            raise AssistantDisabledError(
                "The AI assistant is not configured on this server; the game works without it"
            )
        self._limiter.check(str(facilitator_id))
        if self._budget is not None:
            self._budget.check(
                BUDGET_KEY, "The assistant has used its daily budget on this server; try tomorrow"
            )
        return self._client

    def _structured[T: BaseModel](
        self,
        client: LlmClient,
        usage: _Usage,
        model: str,
        prompt: str,
        tool: dict[str, Any],
        schema: type[T],
        check: Callable[[T], str | None],
        *,
        accept_after_repair: bool = False,
        repair_until: float | None = None,
        max_tokens: int | None = None,
    ) -> tuple[T, LlmReply]:
        """Make the model answer through ``tool``, validate, and repair once if needed.

        With ``accept_after_repair`` an answer that is well-formed but still fails ``check``
        after the repair is returned anyway (the caller reports the problem to the user). With
        ``repair_until`` (a ``time.monotonic()`` value) the repair is skipped when it is too late
        for a second answer. ``max_tokens`` defaults to the limit of the retrospective or of an
        event answer.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        if max_tokens is None:
            max_tokens = RETRO_MAX_TOKENS if tool is prompts.SUBMIT_RETRO_TOOL else EVENT_MAX_TOKENS
        problem = "no answer"
        for attempt in range(2):
            try:
                reply = client.complete(
                    model=model,
                    system=prompts.SYSTEM_PROMPT,
                    messages=messages,
                    tools=[tool],
                    max_tokens=max_tokens,
                    # Not forced with tool_choice: the chat model refuses a forced tool (the API
                    # answers 400, seen in production). The prompt asks for the tool, it is the
                    # only one offered, and an answer without it is repaired once below.
                    tool_choice=None,
                )
            except AssistantUnavailableError:
                # No session work here: for the retrospective this runs in a worker thread.
                usage.log("llm_error")
                raise
            usage.add(reply)
            call = next((c for c in reply.tool_calls if c.name == tool["name"]), None)
            if reply.stop_reason == "max_tokens":
                problem = "the answer was too long and was cut off; write a shorter one"
            elif call is None:
                problem = f"you did not call {tool['name']}"
            else:
                try:
                    answer = schema.model_validate(_unquote_lists(call.arguments))
                except ValidationError as exc:
                    problem = "; ".join(
                        f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
                        for err in exc.errors()
                    )
                else:
                    issue = check(answer)
                    if issue is None or (accept_after_repair and attempt == 1):
                        return answer, reply
                    problem = issue
            if repair_until is not None and time.monotonic() > repair_until:
                break  # no time left for a second answer
            if attempt == 0:
                messages.append({"role": "assistant", "content": reply.content})
                if call is not None:
                    messages.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": call.id,
                                    "content": prompts.REPAIR_TEMPLATE.format(
                                        problem=problem, tool=tool["name"]
                                    ),
                                    "is_error": True,
                                }
                            ],
                        }
                    )
                else:
                    messages.append(
                        {
                            "role": "user",
                            "content": prompts.REPAIR_TEMPLATE.format(
                                problem=problem, tool=tool["name"]
                            ),
                        }
                    )
        usage.log("invalid_answer", problem=problem[:200])
        raise AssistantUnavailableError(f"The AI answer could not be used: {problem[:200]}")


def _template_proposal(count: int, reason: str) -> CardsProposalOut:
    logger.info("card proposals from the template: %s", reason)
    return CardsProposalOut(
        cards=template_cards(count), source="template", fallback_reason=reason, model=TEMPLATE_MODEL
    )


def _unquote_lists(arguments: dict[str, Any]) -> dict[str, Any]:
    """Smaller models sometimes send a list argument as a JSON string ("[...]"): read it as the
    list it means, so the answer is not lost to a formality."""
    fixed = dict(arguments)
    for key, value in arguments.items():
        if isinstance(value, str) and value.strip().startswith("["):
            try:
                parsed = json.loads(value)
            except ValueError:
                continue
            if isinstance(parsed, list):
                fixed[key] = parsed
    return fixed


def _restore_retro(content: RetroContent, names: dict[str, str]) -> RetroContent:
    """The draft with the real team names where the model or the template wrote "Team 1"."""
    if not names:
        return content
    return content.model_copy(
        update={
            "summary": restore_team_names(content.summary, names)[:600],
            "went_well": [restore_team_names(text, names) for text in content.went_well],
            "to_improve": [restore_team_names(text, names) for text in content.to_improve],
            "experiments": [restore_team_names(text, names) for text in content.experiments],
        }
    )


def _retro_texts(content: RetroContent) -> list[str]:
    return [content.summary, *content.went_well, *content.to_improve, *content.experiments]


def _draft_out(draft: AiDraft) -> DraftOut:
    return DraftOut(
        id=draft.id,
        kind=draft.kind,
        team_id=draft.team_id,
        content=draft.content,
        model=draft.model,
        status=draft.status,
        created_at=draft.created_at,
        reviewed_at=draft.reviewed_at,
        team_day=draft.team_day,
    )
