import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { Home as HomeIcon, LogIn, Newspaper, Radio, UserPlus, Users } from "lucide-react";
import Navbar from "./components/Navbar";
import ProtectedRoute from "./components/ProtectedRoute";
import Sidebar from "./components/Sidebar";
import { AuthProvider, useAuth } from "./context/AuthContext";
import Admin from "./pages/Admin";
import ExternalMatch from "./pages/ExternalMatch";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Match from "./pages/Match";
import News from "./pages/News";
import PlayerProfile from "./pages/PlayerProfile";
import Players from "./pages/Players";
import Signup from "./pages/Signup";

function MobileBottomNav() {
  const { isAuthenticated } = useAuth();
  const items = [
    { to: "/", label: "Matches", icon: HomeIcon, end: true },
    { to: "/players", label: "Players", icon: Users },
    { to: "/news", label: "News", icon: Newspaper },
    { to: "/match/demo", label: "AI Demo", icon: Radio },
    ...(!isAuthenticated
      ? [
          { to: "/login", label: "Login", icon: LogIn },
          { to: "/signup", label: "Sign Up", icon: UserPlus },
        ]
      : []),
  ];

  return (
    <nav
      aria-label="Mobile Navigation"
      className="fixed inset-x-0 bottom-0 z-40 flex items-center justify-around border-t border-slate-800/80 bg-[#090f1d]/95 px-2 py-2 backdrop-blur md:hidden"
    >
      {items.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          className={({ isActive }) =>
            `flex flex-col items-center gap-1 rounded-lg px-3 py-1 text-[11px] font-medium ${
              isActive ? "text-emerald-400" : "text-slate-400"
            }`
          }
        >
          <Icon className="h-4 w-4" aria-hidden="true" />
          <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <div className="flex min-h-screen bg-[#060a14] text-slate-100">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col">
            <Navbar />
            <main className="flex-1 overflow-x-hidden px-4 py-6 pb-24 sm:px-6 lg:px-10 md:pb-8">
              <div className="mx-auto max-w-6xl">
                <Routes>
                  <Route path="/" element={<Home />} />
                  <Route path="/news" element={<News />} />
                  <Route path="/players" element={<Players />} />
                  <Route path="/player/:playerId" element={<PlayerProfile />} />
                  <Route path="/live-match/:externalId" element={<ExternalMatch />} />
                  <Route path="/match/:id" element={<Match />} />
                  <Route path="/login" element={<Login />} />
                  <Route path="/signup" element={<Signup />} />
                  <Route
                    path="/admin"
                    element={
                      <ProtectedRoute requireAdmin>
                        <Admin />
                      </ProtectedRoute>
                    }
                  />
                </Routes>
              </div>
            </main>
          </div>
          <MobileBottomNav />
        </div>
      </BrowserRouter>
    </AuthProvider>
  );
}
