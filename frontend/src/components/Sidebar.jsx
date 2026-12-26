import { NavLink } from "react-router-dom";
import { Home as HomeIcon, LogIn, Newspaper, Radio, ShieldCheck, UserPlus, Users } from "lucide-react";
import { useAuth } from "../context/AuthContext";

function navClass({ isActive }) {
  return [
    "flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm font-medium transition",
    isActive
      ? "bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30"
      : "text-slate-400 hover:bg-slate-800/60 hover:text-white",
  ].join(" ");
}

export default function Sidebar() {
  const { isAuthenticated, user, isAdmin } = useAuth();

  return (
    <aside className="hidden w-64 shrink-0 flex-col justify-between border-r border-slate-800/80 bg-[#090f1d] p-5 md:flex">
      <div>
        <div className="mb-8 flex items-center gap-2.5 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30">
            <Radio className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <p className="text-base font-bold leading-none text-white">Krikbuzz</p>
            <p className="mt-0.5 text-[11px] font-semibold uppercase tracking-widest text-emerald-400">
              Live
            </p>
          </div>
        </div>

        <nav aria-label="Primary" className="space-y-1.5">
          <NavLink to="/" end className={navClass}>
            <HomeIcon className="h-4 w-4" aria-hidden="true" />
            <span>Match Centre</span>
          </NavLink>
          <NavLink to="/news" className={navClass}>
            <Newspaper className="h-4 w-4" aria-hidden="true" />
            <span>News</span>
          </NavLink>
          <NavLink to="/players" className={navClass}>
            <Users className="h-4 w-4" aria-hidden="true" />
            <span>Players</span>
          </NavLink>
          <NavLink to="/match/demo" className={navClass}>
            <Radio className="h-4 w-4" aria-hidden="true" />
            <span>AI DEMO</span>
          </NavLink>
          {isAdmin && (
            <NavLink to="/admin" className={navClass}>
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              <span>Admin Console</span>
            </NavLink>
          )}
          {!isAuthenticated && (
            <>
              <NavLink to="/login" className={navClass}>
                <LogIn className="h-4 w-4" aria-hidden="true" />
                <span>Login</span>
              </NavLink>
              <NavLink to="/signup" className={navClass}>
                <UserPlus className="h-4 w-4" aria-hidden="true" />
                <span>Sign Up</span>
              </NavLink>
            </>
          )}
        </nav>
      </div>

      {isAuthenticated && (
        <div className="rounded-xl border border-slate-800/80 bg-slate-900/50 p-3.5">
          <div className="flex items-center gap-2">
            {isAdmin && (
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
            )}
            <p className="truncate text-xs font-semibold text-white">{user?.name}</p>
          </div>
          <p className="mt-0.5 truncate text-[11px] text-slate-400">{user?.email}</p>
        </div>
      )}
    </aside>
  );
}
