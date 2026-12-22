"""Use cases of game sessions: create, add teams, join as a player, choose the team captain."""

import secrets
import string
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agilesim.config import Settings
from agilesim.core import security
from agilesim.core.constants import JOIN_CODE_LENGTH, ROLE_PARTICIPANT
from agilesim.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
)
from agilesim.db.enums import CycleTimeDefinition, LeadTimeConvention, SessionStatus
from agilesim.db.models import GameSession, Participant, Team
from agilesim.repositories.retro import RetroRepository
from agilesim.repositories.sessions import (
    ParticipantRepository,
    SessionRepository,
    TeamRepository,
)
from agilesim.schemas.sessions import JoinRequest, JoinResponse, ParticipantOut, TeamOut
from agilesim.services.teams import refresh_captain, team_out
from agilesim.services.templates import copy_scenario

SCENARIO_CODE = "startup-flow"
SCRUM_SCENARIO_CODE = "legoscrum"
JOIN_CODE_ALPHABET = string.ascii_uppercase + string.digits
JOIN_CODE_ATTEMPTS = 10


class SessionService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._games = SessionRepository(session)
        self._teams = TeamRepository(session)
        self._participants = ParticipantRepository(session)
        self._retros = RetroRepository(session)

    # ------------------------------------------------------------------ facilitator use cases

    def create(
        self,
        facilitator_id: uuid.UUID,
        name: str,
        lead_time_convention: LeadTimeConvention = LeadTimeConvention.DIFFERENCE,
        cycle_time_definition: CycleTimeDefinition = CycleTimeDefinition.ACTIVE,
        **settings: Any,
    ) -> GameSession:
        """A new session in the lobby; the metric conventions are fixed for the whole game.

        ``settings``: ``emergency_penalty``, ``dev_bonus_capped``, ``ai_free_text``,
        ``total_days``, ``retro_after_day``, ``retro_minutes`` and, for a LegoScrum session,
        ``sprint_count`` (US-26).

        A Startup Flow session plays on its own copy of the latest template (0017): the
        facilitator edits the cards of her session in the lobby, and the template and every
        other session stay as they are."""
        code = SCRUM_SCENARIO_CODE if settings.get("sprint_count") else SCENARIO_CODE
        scenario = self._games.latest_scenario(code)
        if scenario is None:
            msg = f"Scenario {code!r} is not loaded"
            raise NotFoundError(msg)
        for _ in range(JOIN_CODE_ATTEMPTS):
            join_code = self.new_join_code()
            if self._games.join_code_exists(join_code):
                continue
            try:
                game = self._games.add(
                    facilitator_id,
                    scenario.id,
                    name,
                    join_code,
                    lead_time_convention=lead_time_convention,
                    cycle_time_definition=cycle_time_definition,
                    **settings,
                )
                if code == SCENARIO_CODE:
                    own = copy_scenario(self._session, scenario, owner_session_id=game.id)
                    game.scenario_id = own.id
                    self._session.flush()
                self._session.commit()
            except IntegrityError:  # another request took the code between check and insert
                self._session.rollback()
                continue
            return game
        msg = "Could not generate a free join code"
        raise ConflictError(msg)

    def list_for_facilitator(self, facilitator_id: uuid.UUID) -> list[GameSession]:
        return self._games.list_for_facilitator(facilitator_id)

    def owned(self, session_id: uuid.UUID, facilitator_id: uuid.UUID) -> GameSession:
        """The session, provided that this facilitator runs it."""
        game = self.get(session_id)
        if game.facilitator_id != facilitator_id:
            raise ForbiddenError("This session belongs to another facilitator")
        return game

    def get(self, session_id: uuid.UUID) -> GameSession:
        game = self._games.get(session_id)
        if game is None:
            raise NotFoundError("Session not found")
        return game

    def add_team(self, session_id: uuid.UUID, facilitator_id: uuid.UUID, name: str) -> Team:
        game = self.owned(session_id, facilitator_id)
        if game.status is not SessionStatus.LOBBY:
            # a team added later would never get its cards, so teams are fixed at the start
            raise ConflictError("Teams can only be added before the game starts")
        if self._teams.name_exists(game.id, name):
            raise ConflictError("A team with this name already exists in the session")
        try:
            team = self._teams.add(game.id, name)
            self._session.commit()
        except IntegrityError as exc:  # the same name was added between check and insert
            self._session.rollback()
            raise ConflictError("A team with this name already exists in the session") from exc
        return team

    def list_teams(self, session_id: uuid.UUID) -> list[Team]:
        return self._teams.list_for_session(self.get(session_id).id)

    def team_outs(self, session_id: uuid.UUID, viewer_id: uuid.UUID | None = None) -> list[TeamOut]:
        """The teams of a session with their day, captain and votes (and the calling player's
        own vote on the player's team)."""
        members = self._participants.members_by_team(session_id)
        in_retro = self._retros.open_teams(session_id)
        return [
            team_out(
                team, members.get(team.id, []), viewer_id=viewer_id, in_retro=team.id in in_retro
            )
            for team in self.list_teams(session_id)
        ]

    def team_out(self, team: Team, viewer_id: uuid.UUID | None = None) -> TeamOut:
        return self._out(team, self._participants.members(team.id), viewer_id)

    def _out(
        self, team: Team, members: list[Participant], viewer_id: uuid.UUID | None = None
    ) -> TeamOut:
        in_retro = self._retros.open_for_team(team.id) is not None
        return team_out(team, members, viewer_id=viewer_id, in_retro=in_retro)

    def list_participants(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID
    ) -> list[Participant]:
        return self._participants.list_for_session(self.owned(session_id, facilitator_id).id)

    def assign_team(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        participant_id: uuid.UUID,
        team_id: uuid.UUID | None,
    ) -> Participant:
        """Put a participant into a team, move them to another one or take them out (US-03).

        Once the game runs, only a player who waits without a team can be put into one: a
        player who changed teams mid-game would act on a board that is no longer theirs (M1).
        """
        game = self.owned(session_id, facilitator_id)
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")
        participant = self._participants.get(participant_id)
        if participant is None or participant.session_id != game.id:
            raise NotFoundError("Participant not found in this session")
        if (
            game.status is SessionStatus.RUNNING
            and participant.team_id is not None
            and participant.team_id != team_id
        ):
            raise ConflictError("Players change teams only in the lobby")
        new_team: Team | None = None
        if team_id is not None:
            new_team = self._teams.get(team_id)
            if new_team is None or new_team.session_id != game.id:
                raise NotFoundError("Team not found in this session")
        old_team_id = participant.team_id
        if old_team_id != team_id:
            # A vote belongs to the team: the player's own vote and the votes for the player
            # are dropped when the player changes teams (0017).
            participant.captain_vote_id = None
            for member in self._participants.list_for_session(game.id):
                if member.captain_vote_id == participant.id:
                    member.captain_vote_id = None
        participant.team_id = team_id
        self._session.flush()
        old_team = self._teams.get(old_team_id) if old_team_id is not None else None
        for team in (old_team, new_team):
            if team is not None:
                refresh_captain(team, self._participants.members(team.id))
        self._session.commit()
        return participant

    def update_settings(
        self,
        session_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        *,
        changes: dict[str, Any],
    ) -> GameSession:
        """Change the settings named in ``changes``: the AI opt-in (US-23) and the retrospective
        (0020) at any time, the number of days in the lobby."""
        game = self.owned(session_id, facilitator_id)
        total_days = changes.get("total_days")
        if total_days is not None and total_days != game.total_days:
            if game.status is not SessionStatus.LOBBY:
                raise ConflictError("The number of days can be changed only in the lobby")
            game.total_days = total_days
        if changes.get("ai_free_text") is not None:
            game.ai_free_text = changes["ai_free_text"]
        if "retro_after_day" in changes:  # None switches the automatic retrospective off
            game.retro_after_day = changes["retro_after_day"]
        if changes.get("retro_minutes") is not None:
            game.retro_minutes = changes["retro_minutes"]
        self._session.commit()
        return game

    # ------------------------------------------------------------------ the team captain (0017)

    def vote_captain(
        self, team_id: uuid.UUID, voter_id: uuid.UUID, candidate_id: uuid.UUID
    ) -> TeamOut:
        """A player votes for a member of the own team as captain; voting again changes the
        vote. The member with the most votes is the captain (a tie: who joined first)."""
        team = self._teams.get(team_id)
        if team is None:
            raise NotFoundError("Team not found")
        voter = self._participants.get(voter_id)
        if voter is None or voter.team_id != team.id:
            raise ForbiddenError("You are not a player of this team")
        game = self.get(team.session_id)
        self._captain_changes_allowed(game)
        candidate = self._participants.get(candidate_id)
        if candidate is None or candidate.team_id != team.id:
            raise RuleViolationError("Vote for a member of your own team")
        voter.captain_vote_id = candidate.id
        self._session.flush()
        members = self._participants.members(team.id)
        refresh_captain(team, members)
        self._session.commit()
        return self._out(team, members, voter.id)

    def set_captain(
        self,
        session_id: uuid.UUID,
        team_id: uuid.UUID,
        facilitator_id: uuid.UUID,
        participant_id: uuid.UUID | None,
    ) -> TeamOut:
        """The facilitator sets the captain (an override of the vote), or with None hands the
        choice back to the vote."""
        game = self.owned(session_id, facilitator_id)
        team = self._teams.get(team_id)
        if team is None or team.session_id != game.id:
            raise NotFoundError("Team not found in this session")
        self._captain_changes_allowed(game)
        members = self._participants.members(team.id)
        if participant_id is None:
            team.captain_by_facilitator = False
        else:
            chosen = next((member for member in members if member.id == participant_id), None)
            if chosen is None:
                raise RuleViolationError("The captain must be a member of the team")
            team.captain_by_facilitator = True
            team.captain_id = chosen.id
        refresh_captain(team, members)
        self._session.commit()
        return self._out(team, members)

    @staticmethod
    def _captain_changes_allowed(game: GameSession) -> None:
        if game.kind == "scrum":
            raise ConflictError("This is a LegoScrum session")
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")

    def set_timer(
        self, session_id: uuid.UUID, facilitator_id: uuid.UUID, minutes: int
    ) -> GameSession:
        """Set the advisory timer of the whole game (Q14, 0018), or stop it with 0 minutes.

        In the lobby only the length is stored: the countdown starts with the game. While the
        game runs it starts now. A team's new day never touches it, a pause holds it, and the
        end of the game stops it. A LegoScrum session has a timer per phase instead: there the
        facilitator only restarts the running phase's timer."""
        game = self.owned(session_id, facilitator_id)
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The game is over")
        if game.kind == "scrum":
            if game.status is not SessionStatus.RUNNING:
                raise ConflictError("The phase timer starts with each phase of the game")
        else:
            game.timer_minutes = minutes or None
        if game.status is SessionStatus.RUNNING:
            # During a pause the countdown stands still, so it starts from the moment of the
            # pause.
            start = game.paused_at or datetime.now(UTC)
            game.timer_ends_at = start + timedelta(minutes=minutes) if minutes else None
        self._session.commit()
        return game

    # ------------------------------------------------------------------ player use cases

    def join(self, request: JoinRequest) -> JoinResponse:
        if not request.consent:
            raise RuleViolationError("Consent to the processing of game data is required")
        game = self._games.get_by_join_code(request.join_code.upper())
        if game is None:
            raise NotFoundError("No session with this join code")
        if game.status is SessionStatus.FINISHED:
            raise ConflictError("The session is finished")
        if request.team_id is not None:
            team = self._teams.get(request.team_id)
            if team is None or team.session_id != game.id:
                raise NotFoundError("Team not found in this session")
        if self._participants.name_exists(game.id, request.display_name):
            raise ConflictError("This name is already taken in the session")

        token, token_hash = security.new_join_token()
        try:
            participant = self._participants.add(
                game.id, request.team_id, request.display_name, token_hash
            )
            if request.team_id is not None:
                team = self._teams.get(request.team_id)
                if team is not None:  # checked above; the first member is the first captain
                    refresh_captain(team, self._participants.members(team.id))
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ConflictError("This name is already taken in the session") from exc
        return self._join_response(participant, token)

    def rejoin(self, rejoin_token: str) -> JoinResponse:
        participant = self._participants.get_by_token_hash(security.hash_join_token(rejoin_token))
        if participant is None:
            raise NotFoundError("Unknown rejoin token")
        return self._join_response(participant, rejoin_token)

    def me(self, participant_id: uuid.UUID) -> Participant:
        """The calling participant, with the team the facilitator may have changed."""
        participant = self._participants.get(participant_id)
        if participant is None:
            raise NotFoundError("Participant not found")
        return participant

    def participant_session_id(self, participant_id: uuid.UUID) -> uuid.UUID | None:
        participant = self._participants.get(participant_id)
        return participant.session_id if participant else None

    def teams_by_join_code(self, join_code: str) -> list[TeamOut]:
        """The teams a visitor can join: no player names before joining (data minimisation)."""
        game = self._games.get_by_join_code(join_code.upper())
        if game is None:
            raise NotFoundError("No session with this join code")
        return [team_out(team, [], public=True) for team in self._teams.list_for_session(game.id)]

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def new_join_code() -> str:
        return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))

    def _join_response(self, participant: Participant, rejoin_token: str) -> JoinResponse:
        access_token = security.create_access_token(
            participant.id,
            ROLE_PARTICIPANT,
            secret=self._settings.jwt_secret,
            ttl=self._settings.access_token_ttl,
        )
        return JoinResponse(
            access_token=access_token,
            rejoin_token=rejoin_token,
            participant=ParticipantOut.model_validate(participant),
        )
