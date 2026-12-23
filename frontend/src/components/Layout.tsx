import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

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

const TITLES: Record<string, string> = {
  "/": "AgileSim",
  "/login": "Facilitator sign in – AgileSim",
  "/register": "Create a facilitator account – AgileSim",
  "/join": "Join a game – AgileSim",
  "/sessions": "Your sessions – AgileSim",
  "/admin": "Administration – AgileSim",
  "/play": "Your game – AgileSim",
};

/** The browser tab title of a route, so every page has its own (WCAG 2.4.2). */
export function pageTitle(pathname: string): string {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  if (path.startsWith("/sessions/")) {
    return "Session – AgileSim";
  }
  return TITLES[path] ?? "Page not found – AgileSim";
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

function isWide(pathname: string): boolean {
  return pathname.startsWith("/sessions/") || pathname.startsWith("/play");
}

export function Layout() {
  const { auth, signOut } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const isAdmin = useIsAdmin(auth?.role === "facilitator" ? auth.token : null);

  useEffect(() => {
    document.title = pageTitle(pathname);
  }, [pathname]);

  const handleSignOut = () => {
    signOut();
    navigate("/");
  };

  return (
    <div className="shell">
      <header className="topbar">
        <Link to="/" className="brand">
          <BrandMark />
          <span className="brand-name">AgileSim</span>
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
      {/* A session needs the width for its board; set by the address, so it never jumps. */}
      <main className={`page${isWide(pathname) ? " page-wide" : ""}`}>
        <Outlet />
      </main>
      <footer className="footer">
        <ApiStatus />
      </footer>
    </div>
  );
}
