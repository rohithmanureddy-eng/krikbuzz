import { LogOut, Radio, ShieldCheck, User } from "lucide-react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

export default function Navbar() {
  const { user, isAuthenticated, isAdmin, logout } = useAuth();

  return (
    <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-[#090f1d]/90 px-4 py-3 backdrop-blur md:px-8">
      <Link to="/" className="flex items-center gap-2 md:hidden">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
          <Radio className="h-4 w-4" aria-hidden="true" />
        </span>
        <span className="text-sm font-bold text-white">
          Krikbuzz <span className="text-emerald-400">Live</span>
        </span>
      </Link>

      <p className="hidden text-xs font-medium text-slate-400 md:block">
        Real-Time Cricket Match Centre
      </p>

      <div className="flex items-center gap-2.5">
        {isAuthenticated ? (
          <>
            <div className="hidden items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/70 px-3 py-1.5 sm:flex">
              {isAdmin ? (
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              ) : (
                <User className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
              )}
              <span className="text-xs font-medium text-slate-200">{user?.name}</span>
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-bold uppercase text-emerald-300">
                {user?.role}
              </span>
            </div>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900/70 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:border-rose-500/40 hover:text-rose-300"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Logout</span>
            </button>
          </>
        ) : (
          <div className="flex items-center gap-2">
            <Link
              to="/login"
              className="rounded-xl border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 transition hover:border-slate-500 hover:text-white"
            >
              Sign in
            </Link>
            <Link
              to="/signup"
              className="rounded-xl bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition hover:bg-emerald-400"
            >
              Sign up
            </Link>
          </div>
        )}
      </div>
    </header>
  );
}
