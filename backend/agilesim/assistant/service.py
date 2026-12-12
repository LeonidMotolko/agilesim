"""The assistant's use cases: chat with tools, event proposal and retrospective draft."""

import json
import logging
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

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
    restore_team_names,
)
from agilesim.config import Settings
from agilesim.core.constants import GAME_DAYS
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
    EventSource,
    EventStatus,
    SessionStatus,
)
from agilesim.db.models import AiDraft, GameEvent, GameSession, Participant
from agilesim.repositories.events import EventRepository
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.rules.events import EffectError, EffectParams, check_effect, effect_text
from agilesim.schemas.assistant import (
    MAX_HISTORY,
    AffectedCards,
    AssistantStatusOut,
    ChatReply,
    ChatRequest,
    DraftOut,
    DraftReview,
    EventEffectOut,
    EventEffectRequest,
    EventProposalOut,
    EventProposalRequest,
    FeedbackOut,
    RetroContent,
    RetroDraftOut,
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


class _EventAnswer(BaseModel):
    title: str
    description: str
    action: str
    cards: list[int] = []
    reason: str


class _EffectAnswer(BaseModel):
    title: str
    description: str
    effect: str
    stage: str | None = None
    amount: int | None = None
    points: int | None = None
    reason: str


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

    def _scheduled_event_today(self, game: GameSession) -> tuple[GameEvent, Any]:
        for event, template in EventRepository(self._session).list_for_session(game.id):
            if (
                event.day == game.current_day
                and event.source is EventSource.TEMPLATE
                and template is not None
                and event.status in (EventStatus.PROPOSED, EventStatus.CONFIRMED)
            ):
                return event, template
        raise ConflictError("No scheduled event waits today")

    def propose_event(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventProposalRequest
    ) -> EventProposalOut:
        """Word today's scheduled event for the board state (US-24, Q22).

        The scenario fixes the event days and effects; the AI writes the text and names the
        action and the cards. An action outside the allowed list (the event's own effect) or a
        card the rules would not touch discards the draft. Nothing changes in the game until the
        facilitator approves the draft (``review_draft``) and then applies the event.
        """
        game = self._owned(session_id, facilitator_id)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("Events can be proposed only while the game is running")
        event, template = self._scheduled_event_today(game)
        client = self._ready(facilitator_id)
        # Without the opt-in nothing the facilitator typed goes to the model (US-23 AC1): team
        # labels instead of names, no session name, own events by their effect only, and the
        # scenario's text of the event instead of a wording she edited (SessionTools).
        neutral = not game.ai_free_text
        tools = SessionTools(self._session, game, facilitator_id, neutral=neutral)
        labels = tools.team_labels()
        names = tools.label_names()
        affected = EventService(self._session).affected_cards(game, template)
        allowed_cards = {number for _, numbers in affected for number in numbers}
        facts = {
            "overview": tools.overview(),
            "teams": [tools.team_metrics(team) for team in self._teams.list_for_session(game.id)],
        }
        allowed = [template.effect.value]
        hint = body.hint.strip() if game.ai_free_text else ""
        title, description = (
            (template.title, template.description) if neutral else (event.title, event.description)
        )
        prompt = prompts.EVENT_PROPOSAL_TEMPLATE.format(
            day=game.current_day,
            days=GAME_DAYS,
            event=json.dumps(
                {"title": title, "description": description, "effect": template.effect.value},
                ensure_ascii=False,
            ),
            allowed=", ".join(allowed),
            affected=json.dumps(
                {labels.get(team.id, team.name): numbers for team, numbers in affected},
                ensure_ascii=False,
            ),
            facts=json.dumps(facts, ensure_ascii=False),
            hint=hint or "(none)",
        )
        self._session.commit()  # no transaction stays open while the AI answers (A14)
        usage = _Usage("event_proposal", game.id)
        model = self._settings.assistant_fast_model
        outside = False

        def check(answer: _EventAnswer) -> str | None:
            nonlocal outside
            outside = False
            if not answer.title.strip() or len(answer.title) > MAX_EVENT_TITLE:
                return f"the title must have 1 to {MAX_EVENT_TITLE} characters"
            if not answer.description.strip() or len(answer.description) > MAX_EVENT_DESCRIPTION:
                return f"the description must have 1 to {MAX_EVENT_DESCRIPTION} characters"
            if answer.action.strip() not in allowed:
                outside = True
                return f"the action must be one of: {', '.join(allowed)}"
            unknown = sorted(set(answer.cards) - allowed_cards)
            if unknown:
                outside = True
                return f"these cards are not affected by the event: {unknown}"
            return None

        try:
            answer, reply = self._structured(
                client, usage, model, prompt, prompts.SUBMIT_EVENT_TOOL, _EventAnswer, check
            )
        except AssistantUnavailableError as exc:
            if outside:
                raise RuleViolationError(
                    "The AI proposed an action outside the allowed list; the draft was discarded"
                ) from exc
            raise
        if names:
            # The facilitator reads the real team names where the model wrote "Team 1".
            answer = answer.model_copy(
                update={
                    "title": restore_team_names(answer.title, names),
                    "description": restore_team_names(answer.description, names),
                    "reason": restore_team_names(answer.reason, names),
                }
            )
        content = {**answer.model_dump(), "event_id": str(event.id)}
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
        usage.log("ok", event_id=str(event.id))
        return EventProposalOut(
            event=EventService.out_of(event, template),
            title=answer.title.strip(),
            description=answer.description.strip(),
            action=answer.action.strip(),
            affected=[
                AffectedCards(team_id=team.id, team_name=team.name, cards=numbers)
                for team, numbers in affected
            ],
            reason=answer.reason,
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
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("Events can be added only while the game is running")
        client = self._ready(facilitator_id)
        prompt = prompts.EVENT_EFFECT_TEMPLATE.format(
            day=game.current_day,
            days=GAME_DAYS,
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
            day=game.current_day,
            days=GAME_DAYS,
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

        An edited retrospective is checked against the game data again. An approved event draft
        gives today's scheduled event its (edited) wording; the facilitator then applies it.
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
            # Locked like apply and dismiss: the wording never changes while the day closes.
            SessionRepository(self._session).get_for_update(game.id)
            data = json.loads(draft.content)
            found = EventRepository(self._session).get(game.id, uuid.UUID(data["event_id"]))
            if found is None:
                raise NotFoundError("The event of this draft no longer exists")
            event = found[0]
            if event.status not in (EventStatus.PROPOSED, EventStatus.CONFIRMED):
                raise ConflictError(f"The event is already {event.status.value}")
            event.title = (body.title or data["title"]).strip()[:120]
            event.description = (body.description or data["description"]).strip()[:2000]
            data.update(title=event.title, description=event.description)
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
        """The approved retrospective feedback of the player's own team (US-23)."""
        participant = self._session.get(Participant, participant_id)
        if participant is None or participant.team_id != team_id:
            raise ForbiddenError("You are not a player of this team")
        drafts = self._session.scalars(
            sa.select(AiDraft)
            .where(
                AiDraft.team_id == team_id,
                AiDraft.kind == AiDraftKind.RETRO_FEEDBACK,
                AiDraft.status == AiDraftStatus.APPROVED,
            )
            .order_by(AiDraft.reviewed_at.desc())
        )
        return [
            FeedbackOut(
                draft_id=d.id,
                content=RetroContent.model_validate_json(d.content),
                approved_at=d.reviewed_at,
            )
            for d in drafts
        ]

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
    ) -> tuple[T, LlmReply]:
        """Make the model answer through ``tool``, validate, and repair once if needed.

        With ``accept_after_repair`` an answer that is well-formed but still fails ``check``
        after the repair is returned anyway (the caller reports the problem to the user). With
        ``repair_until`` (a ``time.monotonic()`` value) the repair is skipped when it is too late
        for a second answer.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        problem = "no answer"
        for attempt in range(2):
            try:
                reply = client.complete(
                    model=model,
                    system=prompts.SYSTEM_PROMPT,
                    messages=messages,
                    tools=[tool],
                    max_tokens=RETRO_MAX_TOKENS
                    if tool is prompts.SUBMIT_RETRO_TOOL
                    else EVENT_MAX_TOKENS,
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
    )
