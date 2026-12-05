import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";

import { api } from "../services/api";
import { useAuth } from "../state/AuthContext";
import { ApiStatus } from "./ApiStatus";

function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect x="3" y="4" width="26" height="7" rx="2" fill="var(--analysis)" />
      <rect x="3" y="13" width="20" height="7" rx="2" fill="var(--development)" />
      <rect x="3" y="22" width="14" height="7" rx="2" fill="var(--done)" />
    </svg>
  );
}

/** Whether the signed-in facilitator may open the administration (US-28). */
function useIsAdmin(token: string | null): boolean {
  const [admin, setAdmin] = useState<{ token: string; isAdmin: boolean } | null>(null);

  useEffect(() => {
    if (token === null) {
      return undefined;
    }
    const controller = new AbortController();
    api
      .authMe(controller.signal)
      .then((me) => setAdmin({ token, isAdmin: me.is_admin }))
      .catch(() => undefined);
    return () => controller.abort();
  }, [token]);

  // An answer for an earlier sign-in does not count for the next one.
  return admin !== null && admin.token === token && admin.isAdmin;
}

export function Layout() {
  const { auth, signOut } = useAuth();
  const navigate = useNavigate();
  const isAdmin = useIsAdmin(auth?.role === "facilitator" ? auth.token : null);

  const handleSignOut = () => {
    signOut();
    navigate("/");
  };

  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">
          <BrandMark />
          AgileSim
        </Link>
        <nav aria-label="Main">
          {auth?.role === "facilitator" ? <NavLink to="/sessions">Sessions</NavLink> : null}
          {isAdmin ? <NavLink to="/admin">Administration</NavLink> : null}
          {auth?.role === "participant" ? <NavLink to="/play">My board</NavLink> : null}
          {auth === null ? (
            <>
              <NavLink to="/login">Facilitator sign in</NavLink>
              <NavLink to="/join">Join a game</NavLink>
            </>
          ) : (
            <button type="button" className="link-button" onClick={handleSignOut}>
              Sign out
            </button>
          )}
        </nav>
      </header>
      <main className="page">
        <Outlet />
      </main>
      <footer className="footer">
        <ApiStatus />
      </footer>
    </div>
  );
}
