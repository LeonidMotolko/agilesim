"""Captains of the Startup Flow teams (0017): the captain closes the team's day.

Every member votes for one member of the same team and may change the vote; the member with the
most votes is the captain, and a tie goes to the member who joined first (so a team has a captain
from its first member on, before anybody votes). The facilitator can set the captain herself
(``captain_by_facilitator``) and hand the choice back to the vote.

``teams.captain_id`` keeps the result for the database, but the captain is always worked out from
the members as they are now: a captain who left the team or whose data was deleted never closes
a day.
"""

import uuid
from dataclasses import dataclass

from agilesim.db.models import Participant, Team
from agilesim.schemas.sessions import TeamOut, TeamVoteOut


@dataclass(frozen=True, slots=True)
class Captaincy:
    captain: Participant | None
    by_facilitator: bool
    votes: list[tuple[Participant, int]]


def captaincy(team: Team, members: list[Participant]) -> Captaincy:
    """The captain of a team from its members (in the order they joined) and their votes."""
    counts = {member.id: 0 for member in members}
    for member in members:
        vote = member.captain_vote_id
        if vote is not None and vote in counts:
            counts[vote] += 1
    winner: Participant | None = None
    for member in members:  # strictly more votes needed: the earlier member wins a tie
        if winner is None or counts[member.id] > counts[winner.id]:
            winner = member
    votes = [(member, counts[member.id]) for member in members]
    if team.captain_by_facilitator:
        chosen = next((member for member in members if member.id == team.captain_id), None)
        if chosen is not None:
            return Captaincy(chosen, True, votes)
    return Captaincy(winner, False, votes)


def refresh_captain(team: Team, members: list[Participant]) -> None:
    """Store the captain the vote gives (the facilitator's choice stays while it is a member)."""
    current = captaincy(team, members)
    if team.captain_by_facilitator and not current.by_facilitator:
        team.captain_by_facilitator = False  # her captain left the team: the vote decides again
    captain_id = current.captain.id if current.captain is not None else None
    if team.captain_id != captain_id:
        team.captain_id = captain_id


def team_out(
    team: Team,
    members: list[Participant],
    *,
    public: bool = False,
    viewer_id: uuid.UUID | None = None,
    in_retro: bool = False,
) -> TeamOut:
    """A team with its day, captain and votes; ``public`` leaves out the players' names (the
    team list a visitor sees with only the join code). ``viewer_id``: the calling player, whose
    own vote is returned when they are a member of this team (the vote form hides once set)."""
    current = captaincy(team, members)
    captain = current.captain
    viewer = next((member for member in members if member.id == viewer_id), None)
    return TeamOut(
        id=team.id,
        session_id=team.session_id,
        name=team.name,
        current_day=team.current_day,
        finished=team.finished_at is not None,
        captain_id=None if public or captain is None else captain.id,
        captain_name=None if public or captain is None else captain.display_name,
        captain_by_facilitator=current.by_facilitator,
        votes=[]
        if public
        else [
            TeamVoteOut(participant_id=member.id, display_name=member.display_name, votes=count)
            for member, count in current.votes
        ],
        my_vote_id=None if public or viewer is None else viewer.captain_vote_id,
        in_retro=in_retro,
    )
