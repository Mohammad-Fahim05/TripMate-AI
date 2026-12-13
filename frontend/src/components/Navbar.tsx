import { History, LogIn, LogOut, Printer, UserPlus } from "lucide-react";
import { useEffect, useState } from "react";
import type { UserPublic } from "../types/trip";

interface NavbarProps {
  savedPlanCount: number;
  hasActivePlan: boolean;
  onOpenHistory: () => void;
  user?: UserPublic | null;
  onOpenLogin?: () => void;
  onOpenSignup?: () => void;
  onLogout?: () => void;
  isLoggingOut?: boolean;
}

function getInitials(fullName: string): string {
  const parts = fullName.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) {
    return "U";
  }
  if (parts.length === 1) {
    return parts[0].slice(0, 2).toUpperCase();
  }
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function Navbar({
  savedPlanCount,
  hasActivePlan,
  onOpenHistory,
  user = null,
  onOpenLogin,
  onOpenSignup,
  onLogout,
  isLoggingOut = false,
}: NavbarProps) {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 36);
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const navLinkClass =
    "relative rounded-sm pb-1 text-sm font-medium transition-colors after:absolute after:bottom-0 after:left-0 after:h-0.5 after:w-0 after:bg-[#EEC41E] after:transition-all hover:text-[#EEC41E] hover:after:w-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38424D]";

  return (
    <header
      className={`no-print fixed top-0 right-0 left-0 z-40 transition-all duration-300 ${
        scrolled
          ? "bg-white/95 text-[#38424D] shadow-sm backdrop-blur"
          : "bg-[#38424D]/45 text-white backdrop-blur-sm"
      }`}
    >
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-3 py-3 sm:px-6">
        <a
          href="#planner"
          className="flex shrink-0 items-center gap-2 rounded-lg focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
        >
          <img
            src="/images/favicon.png"
            alt="TripMate AI"
            className="h-8 w-8 rounded-lg bg-white p-1 shadow-sm"
          />
          <span className="text-base font-bold tracking-tight sm:text-lg">
            TripMate <span className="text-[#EEC41E]">AI</span>
          </span>
        </a>

        <nav aria-label="Primary Navigation" className="hidden items-center gap-6 md:flex">
          <a href="#planner" className={navLinkClass}>
            Plan Trip
          </a>
        </nav>

        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2.5">
          {hasActivePlan ? (
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1 rounded-full border border-current/25 px-2.5 py-1.5 text-xs font-semibold transition hover:border-[#EEC41E] hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none sm:gap-1.5 sm:px-3.5"
            >
              <Printer className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Print</span>
            </button>
          ) : null}

          {user ? (
            <div className="flex items-center gap-1.5 sm:gap-2">
              <span
                aria-label={`Signed in as ${user.full_name}`}
                className="inline-flex items-center gap-1.5 rounded-full border border-current/25 px-2.5 py-1 text-xs font-semibold"
              >
                <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-[#EEC41E] text-[10px] font-bold text-[#38424D]">
                  {getInitials(user.full_name)}
                </span>
                <span className="hidden max-w-28 truncate sm:inline">{user.full_name}</span>
              </span>
              {onLogout ? (
                <button
                  type="button"
                  disabled={isLoggingOut}
                  onClick={onLogout}
                  className="inline-flex items-center gap-1 rounded-full border border-current/25 px-2.5 py-1.5 text-xs font-semibold transition hover:border-[#EEC41E] hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-60 sm:px-3"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span className="whitespace-nowrap">Log Out</span>
                </button>
              ) : null}
            </div>
          ) : (
            <>
              {onOpenLogin ? (
                <button
                  type="button"
                  onClick={onOpenLogin}
                  className="inline-flex items-center gap-1 rounded-full border border-current/25 px-2.5 py-1.5 text-xs font-semibold transition hover:border-[#EEC41E] hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none sm:px-3"
                >
                  <LogIn className="h-3.5 w-3.5" />
                  <span className="whitespace-nowrap">Log In</span>
                </button>
              ) : null}
              {onOpenSignup ? (
                <button
                  type="button"
                  onClick={onOpenSignup}
                  className="inline-flex items-center gap-1 rounded-full border border-current/25 px-2.5 py-1.5 text-xs font-semibold transition hover:border-[#EEC41E] hover:text-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none sm:px-3"
                >
                  <UserPlus className="h-3.5 w-3.5" />
                  <span className="whitespace-nowrap">Sign Up</span>
                </button>
              ) : null}
            </>
          )}

          <button
            type="button"
            onClick={onOpenHistory}
            className="inline-flex items-center gap-1.5 rounded-full bg-[#EEC41E] px-3 py-1.5 text-xs font-bold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none sm:gap-2 sm:px-4"
          >
            <History className="h-3.5 w-3.5" />
            <span className="whitespace-nowrap">Session History</span>
            <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[#38424D] px-1.5 text-[11px] font-bold text-white">
              {savedPlanCount}
            </span>
          </button>
        </div>
      </div>
    </header>
  );
}
