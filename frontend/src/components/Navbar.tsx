import { History, Printer } from "lucide-react";
import { useEffect, useState } from "react";

interface NavbarProps {
  savedPlanCount: number;
  hasActivePlan: boolean;
  onOpenHistory: () => void;
}

export function Navbar({ savedPlanCount, hasActivePlan, onOpenHistory }: NavbarProps) {
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    function onScroll() {
      setScrolled(window.scrollY > 36);
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const navLinkClass =
    "relative pb-1 text-sm font-medium transition-colors after:absolute after:bottom-0 after:left-0 after:h-0.5 after:w-0 after:bg-[#EEC41E] after:transition-all hover:text-[#EEC41E] hover:after:w-full";

  return (
    <header
      className={`no-print fixed top-0 right-0 left-0 z-40 transition-all duration-300 ${
        scrolled
          ? "bg-white/95 text-[#38424D] shadow-sm backdrop-blur"
          : "bg-[#38424D]/45 text-white backdrop-blur-sm"
      }`}
    >
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3 sm:px-6">
        <a href="#planner" className="flex items-center gap-2.5">
          <img
            src="/images/favicon.png"
            alt="TripMate AI"
            className="h-8 w-8 rounded-lg bg-white p-1 shadow-sm"
          />
          <span className="text-lg font-bold tracking-tight">
            TripMate <span className="text-[#EEC41E]">AI</span>
          </span>
        </a>

        <nav aria-label="Primary Navigation" className="hidden items-center gap-6 md:flex">
          <a href="#planner" className={navLinkClass}>
            Planner
          </a>
          <a href="#destinations" className={navLinkClass}>
            Destinations
          </a>
          <a href="#data-trust" className={navLinkClass}>
            Data &amp; Trust
          </a>
          <a href="#pipeline" className={navLinkClass}>
            4-Agent Pipeline
          </a>
        </nav>

        <div className="flex items-center gap-2.5">
          {hasActivePlan ? (
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 rounded-full border border-current/25 px-3.5 py-1.5 text-xs font-semibold transition hover:border-[#EEC41E] hover:text-[#EEC41E]"
            >
              <Printer className="h-3.5 w-3.5" />
              <span>Print</span>
            </button>
          ) : null}

          <button
            type="button"
            onClick={onOpenHistory}
            className="inline-flex items-center gap-2 rounded-full bg-[#EEC41E] px-4 py-1.5 text-xs font-semibold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115]"
          >
            <History className="h-3.5 w-3.5" />
            <span>Session History</span>
            <span className="inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-[#38424D] px-1.5 text-[11px] font-bold text-white">
              {savedPlanCount}
            </span>
          </button>
        </div>
      </div>
    </header>
  );
}
