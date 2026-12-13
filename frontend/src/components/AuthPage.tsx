import { ArrowLeft, Lock, LogIn, Mail, User, UserPlus } from "lucide-react";
import { useEffect, useState } from "react";
import type { LoginPayload, SignupPayload } from "../types/trip";
import { formatUserFriendlyError } from "../utils/errors";

interface AuthPageProps {
  mode: "login" | "signup";
  onModeChange: (mode: "login" | "signup") => void;
  onBackToPlanner: () => void;
  onLogin: (payload: LoginPayload) => void;
  onSignup: (payload: SignupPayload) => void;
  isSubmitting: boolean;
  submitError: Error | null;
}

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function AuthPage({
  mode,
  onModeChange,
  onBackToPlanner,
  onLogin,
  onSignup,
  isSubmitting,
  submitError,
}: AuthPageProps) {
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [inlineError, setInlineError] = useState<string | null>(null);

  useEffect(() => {
    setInlineError(null);
  }, [mode]);

  const friendlyServerError = submitError ? formatUserFriendlyError(submitError) : null;

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanedEmail = email.trim().toLowerCase();

    if (mode === "signup" && !fullName.trim()) {
      setInlineError("Please enter your full name.");
      return;
    }
    if (!EMAIL_REGEX.test(cleanedEmail)) {
      setInlineError("Please enter a valid email address.");
      return;
    }
    if (mode === "signup") {
      if (password.trim().length < 8) {
        setInlineError("Password must be at least 8 characters.");
        return;
      }
      if (password !== confirmPassword) {
        setInlineError("Passwords do not match.");
        return;
      }
      setInlineError(null);
      onSignup({
        full_name: fullName.trim(),
        email: cleanedEmail,
        password,
      });
      return;
    }

    if (!password) {
      setInlineError("Please enter your password.");
      return;
    }
    setInlineError(null);
    onLogin({
      email: cleanedEmail,
      password,
    });
  }

  const inputClass =
    "w-full rounded-full border-2 border-[#DBDBDB] bg-white px-4 py-2.5 pl-10 text-sm text-[#38424D] transition focus:border-[#EEC41E] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#38424D]";

  return (
    <section
      aria-label={mode === "signup" ? "Sign Up Form" : "Log In Form"}
      className="mx-auto max-w-md px-4 pt-24 pb-16 sm:px-6"
    >
      <div className="rounded-3xl border border-slate-100 bg-white p-6 shadow-traveland-card sm:p-8">
        <div className="mb-5 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={onBackToPlanner}
            className="inline-flex items-center gap-1.5 rounded-full border border-[#DBDBDB] bg-[#F9FAFB] px-3 py-1.5 text-xs font-semibold text-[#38424D] transition hover:border-[#EEC41E] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Trip Planner
          </button>

          <div
            role="tablist"
            aria-label="Account Mode"
            className="inline-flex rounded-full border border-[#DBDBDB] bg-[#F9FAFB] p-0.5 text-xs"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === "login"}
              onClick={() => onModeChange("login")}
              className={`rounded-full px-3 py-1 font-semibold transition ${
                mode === "login"
                  ? "bg-[#38424D] text-white"
                  : "text-[#747E88] hover:text-[#38424D]"
              }`}
            >
              Log In
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "signup"}
              onClick={() => onModeChange("signup")}
              className={`rounded-full px-3 py-1 font-semibold transition ${
                mode === "signup"
                  ? "bg-[#38424D] text-white"
                  : "text-[#747E88] hover:text-[#38424D]"
              }`}
            >
              Sign Up
            </button>
          </div>
        </div>

        <h1 className="text-2xl font-bold text-[#38424D]">
          {mode === "signup" ? "Create Your Account" : "Welcome Back"}
        </h1>
        <p className="mt-1 text-xs text-[#747E88]">
          {mode === "signup"
            ? "Save and sync your TripMate AI itineraries across devices."
            : "Log in to access your saved itineraries across sessions."}
        </p>

        <form onSubmit={handleSubmit} noValidate className="mt-6 space-y-4">
          {mode === "signup" ? (
            <label className="block text-xs font-semibold text-[#38424D]">
              <span className="mb-1.5 block">Full Name</span>
              <div className="relative">
                <User className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[#747E88]" />
                <input
                  aria-label="Full Name"
                  type="text"
                  autoComplete="name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Aarav Sharma"
                  className={inputClass}
                />
              </div>
            </label>
          ) : null}

          <label className="block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">Email Address</span>
            <div className="relative">
              <Mail className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[#747E88]" />
              <input
                aria-label="Email Address"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className={inputClass}
              />
            </div>
          </label>

          <label className="block text-xs font-semibold text-[#38424D]">
            <span className="mb-1.5 block">Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[#747E88]" />
              <input
                aria-label="Password"
                type="password"
                autoComplete={mode === "signup" ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "signup" ? "At least 8 characters" : "Enter your password"}
                className={inputClass}
              />
            </div>
          </label>

          {mode === "signup" ? (
            <label className="block text-xs font-semibold text-[#38424D]">
              <span className="mb-1.5 block">Confirm Password</span>
              <div className="relative">
                <Lock className="pointer-events-none absolute top-1/2 left-3.5 h-4 w-4 -translate-y-1/2 text-[#747E88]" />
                <input
                  aria-label="Confirm Password"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="Re-enter password"
                  className={inputClass}
                />
              </div>
            </label>
          ) : null}

          {inlineError ? (
            <div
              role="alert"
              className="rounded-2xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800"
            >
              {inlineError}
            </div>
          ) : null}

          {!inlineError && friendlyServerError ? (
            <div
              role="alert"
              className="rounded-2xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-xs text-rose-800"
            >
              <p className="font-bold">{friendlyServerError.title}</p>
              <p className="mt-0.5">{friendlyServerError.message}</p>
            </div>
          ) : null}

          <button
            type="submit"
            disabled={isSubmitting}
            className="inline-flex w-full items-center justify-center gap-2 rounded-full bg-[#EEC41E] px-5 py-2.5 text-sm font-bold text-[#38424D] shadow-traveland-gold transition hover:bg-[#D9B115] focus-visible:ring-2 focus-visible:ring-[#38424D] focus-visible:outline-none disabled:opacity-60"
          >
            {mode === "signup" ? (
              <>
                <UserPlus className="h-4 w-4" />
                {isSubmitting ? "Creating Account..." : "Create Account"}
              </>
            ) : (
              <>
                <LogIn className="h-4 w-4" />
                {isSubmitting ? "Logging In..." : "Log In"}
              </>
            )}
          </button>
        </form>

        <div className="mt-5 border-t border-slate-100 pt-4 text-center text-xs text-[#747E88]">
          {mode === "signup" ? (
            <>
              Already have an account?{" "}
              <button
                type="button"
                onClick={() => onModeChange("login")}
                className="font-bold text-[#38424D] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#8A6D05]"
              >
                Log In
              </button>
            </>
          ) : (
            <>
              New to TripMate AI?{" "}
              <button
                type="button"
                onClick={() => onModeChange("signup")}
                className="font-bold text-[#38424D] underline decoration-[#EEC41E] underline-offset-2 hover:text-[#8A6D05]"
              >
                Sign Up
              </button>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
