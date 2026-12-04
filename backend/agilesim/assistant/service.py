"""The assistant's use cases: chat with tools, event proposal and retrospective draft."""

import json
import logging
import time
import uuid
from collections.abc import Callable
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
    ToolError,
    create_ai_event,
)
from agilesim.config import Settings
from agilesim.core.constants import GAME_DAYS
from agilesim.core.errors import (
    AssistantDisabledError,
    AssistantUnavailableError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from agilesim.db.enums import AiDraftKind, AiDraftStatus, SessionStatus
from agilesim.db.models import AiDraft, GameSession
from agilesim.repositories.sessions import SessionRepository, TeamRepository
from agilesim.schemas.assistant import (
    MAX_HISTORY,
    AssistantStatusOut,
    ChatReply,
    ChatRequest,
    DraftOut,
    EventProposalOut,
    EventProposalRequest,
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
RETRO_MAX_TOKENS = 3000


class _EventAnswer(BaseModel):
    title: str
    description: str
    reason: str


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

    def propose_event(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, body: EventProposalRequest
    ) -> EventProposalOut:
        game = self._owned(session_id, facilitator_id)
        if game.status is not SessionStatus.RUNNING:
            raise ConflictError("Events can be proposed only while the game is running")
        client = self._ready(facilitator_id)
        tools = SessionTools(self._session, game, facilitator_id)
        facts = {
            "overview": tools.overview(),
            "teams": [tools.team_metrics(team) for team in self._teams.list_for_session(game.id)],
        }
        prompt = prompts.EVENT_PROPOSAL_TEMPLATE.format(
            day=game.current_day,
            days=GAME_DAYS,
            facts=json.dumps(facts, ensure_ascii=False),
            hint=body.hint.strip() or "(none)",
        )
        usage = _Usage("event_proposal", game.id)
        model = self._settings.assistant_fast_model

        def check(answer: _EventAnswer) -> str | None:
            if not answer.title.strip() or len(answer.title) > MAX_EVENT_TITLE:
                return f"the title must have 1 to {MAX_EVENT_TITLE} characters"
            if not answer.description.strip() or len(answer.description) > MAX_EVENT_DESCRIPTION:
                return f"the description must have 1 to {MAX_EVENT_DESCRIPTION} characters"
            return None

        answer, reply = self._structured(
            client, usage, model, prompt, prompts.SUBMIT_EVENT_TOOL, _EventAnswer, check
        )
        try:
            event = create_ai_event(self._session, game, answer.title, answer.description)
        except ToolError as exc:  # pragma: no cover - the checks above make this unreachable
            raise AssistantUnavailableError(str(exc)) from exc
        draft = AiDraft(
            session_id=game.id,
            kind=AiDraftKind.EVENT,
            prompt=prompt,
            content=answer.model_dump_json(),
            model=reply.model or model,
        )
        self._session.add(draft)
        self._session.flush()
        self._session.refresh(draft)  # reads created_at, set by the database
        self._session.commit()
        usage.log("ok", event_id=str(event.id))
        return EventProposalOut(
            event=EventService.out_of(event),
            reason=answer.reason,
            draft_id=draft.id,
            model=draft.model,
        )

    # ------------------------------------------------------------------ retrospective draft

    def retro_draft(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, team_id: uuid.UUID
    ) -> RetroDraftOut:
        game = self._owned(session_id, facilitator_id)
        if game.status is SessionStatus.LOBBY:
            raise ConflictError("A retrospective needs a started game")
        team = self._teams.get(team_id)
        if team is None or team.session_id != game.id:
            raise NotFoundError("Team not found in this session")
        client = self._ready(facilitator_id)
        tools = SessionTools(self._session, game, facilitator_id)
        facts = {
            "metrics": tools.team_metrics(team),
            "card_flow": tools.card_flow(team)["cards"],
            "overview": {
                key: value
                for key, value in tools.overview().items()
                if key in ("day", "days", "wip_limits_enabled", "wip_limits", "events")
            },
        }
        prompt = prompts.RETRO_FEEDBACK_TEMPLATE.format(
            team=team.name,
            day=game.current_day,
            days=GAME_DAYS,
            facts=json.dumps(facts, ensure_ascii=False),
        )
        usage = _Usage("retro_draft", game.id)
        model = self._settings.assistant_chat_model
        missing: list[float] = []

        def check(content: RetroContent) -> str | None:
            nonlocal missing
            problems = check_claims(_retro_texts(content), facts)
            missing = [problem.value for problem in problems]
            if problems:
                return "these numbers do not match the data: " + "; ".join(
                    problem.reason for problem in problems
                )
            return None

        content, reply = self._structured(
            client,
            usage,
            model,
            prompt,
            prompts.SUBMIT_RETRO_TOOL,
            RetroContent,
            check,
            accept_after_repair=True,
        )
        draft = AiDraft(
            session_id=game.id,
            team_id=team.id,
            kind=AiDraftKind.RETRO_FEEDBACK,
            prompt=prompt,
            content=content.model_dump_json(),
            model=reply.model or model,
        )
        self._session.add(draft)
        self._session.flush()
        self._session.refresh(draft)  # reads created_at, set by the database
        self._session.commit()
        usage.log("ok" if not missing else "unverified_numbers", unverified=len(missing))
        return RetroDraftOut(
            draft_id=draft.id,
            team_id=team.id,
            team_name=team.name,
            content=content,
            verified=not missing,
            unverified_numbers=missing,
            model=draft.model,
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
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, draft_id: uuid.UUID, approve: bool
    ) -> DraftOut:
        game = self._owned(session_id, facilitator_id)
        draft = self._session.get(AiDraft, draft_id)
        if draft is None or draft.session_id != game.id:
            raise NotFoundError("Draft not found")
        if draft.status is not AiDraftStatus.DRAFT:
            raise ConflictError(f"The draft is already {draft.status.value}")
        draft.status = AiDraftStatus.APPROVED if approve else AiDraftStatus.REJECTED
        draft.reviewed_by = facilitator_id
        draft.reviewed_at = datetime.now(UTC)
        self._session.commit()
        logger.info(
            "assistant draft reviewed",
            extra={"draft_kind": draft.kind.value, "outcome": draft.status.value},
        )
        return _draft_out(draft)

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
    ) -> tuple[T, LlmReply]:
        """Make the model answer through ``tool``, validate, and repair once if needed.

        With ``accept_after_repair`` an answer that is well-formed but still fails ``check``
        after the repair is returned anyway (the caller reports the problem to the user).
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
                self._session.rollback()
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
                    answer = schema.model_validate(call.arguments)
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
        raise AssistantUnavailableError("The AI answer could not be used; please try again")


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
