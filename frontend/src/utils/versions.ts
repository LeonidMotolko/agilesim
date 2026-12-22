/**
 * The version of a page's data as the server gives it: "session.team" for a player and
 * "session.sum of the teams" for the facilitator. Both numbers only grow, so two versions are
 * merged part by part, and a page can reload only what depends on the part that changed.
 */

function parts(version: string): [number, number] | null {
  const [session, team, ...rest] = version.split(".").map(Number);
  return session !== undefined &&
    team !== undefined &&
    rest.length === 0 &&
    Number.isFinite(session) &&
    Number.isFinite(team)
    ? [session, team]
    : null;
}

/** The newer of two versions, part by part; an answer that arrives late never goes back. */
export function newerVersion(current: string | null, next: string): string {
  const old = current === null ? null : parts(current);
  const fresh = parts(next);
  if (old === null || fresh === null) {
    return next;
  }
  return `${Math.max(old[0], fresh[0])}.${Math.max(old[1], fresh[1])}`;
}

/** The part that changes with the session: its settings, events, participants. */
export function sessionPart(version: string | null): string | null {
  return version === null ? null : (version.split(".")[0] ?? null);
}

/** The part that changes with the team's board. */
export function teamPart(version: string | null): string | null {
  return version === null ? null : (version.split(".")[1] ?? null);
}

/** Whether data loaded with version `have` already hold everything the team part `wanted` has. */
export function hasTeamPart(have: string | undefined, wanted: string | null): boolean {
  const old = have === undefined || have === "" ? null : parts(have);
  return old !== null && wanted !== null && old[1] >= Number(wanted);
}

/**
 * A player's version after a "change" event of the live stream, which carries the new number of
 * the team or the session (a player only gets the events of the own team). Null: the event does
 * not say it, so the version has to be asked for.
 */
export function versionAfterChange(current: string | null, data: string): string | null {
  const old = current === null ? null : parts(current);
  if (old === null) {
    return null;
  }
  try {
    const change = JSON.parse(data) as { scope?: unknown; version?: unknown };
    if (typeof change.version !== "number") {
      return null;
    }
    if (change.scope === "team") {
      return newerVersion(current, `${old[0]}.${change.version}`);
    }
    return change.scope === "session" ? newerVersion(current, `${change.version}.${old[1]}`) : null;
  } catch {
    return null;
  }
}
