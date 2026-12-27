import React, { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import {
  Check,
  ChevronDown,
  Cpu,
  FolderPlus,
  HardHat,
  KeyRound,
  LogOut,
  ShieldCheck,
  ShoppingBag,
  UserCog,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { ChangePasswordModal } from "./ChangePasswordModal";
import type { RoleType } from "../types/planie";

const ROLE_BADGE_STYLES: Record<string, string> = {
  pm: "bg-teal-500/20 text-teal-200 border-teal-400/30",
  cm: "bg-blue-500/20 text-blue-200 border-blue-400/30",
  procurement: "bg-purple-500/20 text-purple-200 border-purple-400/30",
};

const ROLE_MENU_ICONS: Record<string, React.ReactNode> = {
  pm: <ShieldCheck className="w-4 h-4 text-teal-600" />,
  cm: <HardHat className="w-4 h-4 text-blue-600" />,
  procurement: <ShoppingBag className="w-4 h-4 text-purple-600" />,
};

export const Navbar: React.FC = () => {
  const { user, authConfig, demoAccounts, switchingRole, switchRole, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const [passwordModalOpen, setPasswordModalOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  if (!user) return null;

  const autoSessionActive = Boolean(authConfig?.auto_local_session) && demoAccounts.length > 0;

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  const handleSelectRole = async (role: RoleType) => {
    if (role === user.role) {
      setMenuOpen(false);
      return;
    }
    try {
      const nextUser = await switchRole(role);
      setMenuOpen(false);
      if (location.pathname.includes("/dashboard")) {
        navigate(`${location.pathname}?mode=${nextUser.default_mode}`, { replace: true });
      }
    } catch {
      setMenuOpen(false);
    }
  };

  return (
    <header className="bg-[#0B1B3A] border-b border-slate-800 text-white sticky top-0 z-30 shadow-md">
      <div className="max-w-[1440px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
        <div className="flex items-center gap-6">
          <Link to="/configure" className="flex items-center gap-2.5 group">
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-teal-400 to-blue-600 flex items-center justify-center shadow-inner">
              <Cpu className="w-5 h-5 text-white" />
            </div>
            <div className="leading-tight">
              <div className="text-lg font-extrabold tracking-tight flex items-center">
                <span className="text-white">PLAN</span>
                <span className="text-cyan-400">IE</span>
                <span className="ml-2 text-[10px] font-semibold uppercase tracking-widest px-1.5 py-0.5 rounded bg-white/10 text-cyan-200 border border-white/10">
                  Shimizu DX
                </span>
              </div>
              <p className="text-[11px] text-slate-400 hidden sm:block">
                One-Click AI Technical Estimation Platform
              </p>
            </div>
          </Link>

          <nav className="hidden md:flex items-center gap-1 ml-2">
            <Link
              to="/configure"
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                location.pathname === "/configure"
                  ? "bg-white/15 text-white"
                  : "text-slate-300 hover:text-white hover:bg-white/10"
              }`}
            >
              <FolderPlus className="w-3.5 h-3.5 text-cyan-400" />
              Upload &amp; Configure
            </Link>
          </nav>
        </div>

        <div className="flex items-center gap-3">
          <div
            className={`hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${
              ROLE_BADGE_STYLES[user.role] || ROLE_BADGE_STYLES.pm
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            <span>{user.title_badge}</span>
          </div>

          <div className="text-right hidden lg:block">
            <div className="text-xs font-semibold text-white">
              {user.full_name !== user.title_badge ? user.full_name : user.department}
            </div>
            <div className="text-[11px] text-slate-400">{user.email}</div>
          </div>

          {autoSessionActive ? (
            <div className="relative" ref={menuRef}>
              <button
                type="button"
                disabled={switchingRole}
                onClick={() => setMenuOpen((v) => !v)}
                title="Switch Active Workspace Role"
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold text-slate-200 transition border border-white/10 disabled:opacity-50"
              >
                <UserCog className="w-3.5 h-3.5 text-cyan-300" />
                <span>{switchingRole ? "Switching..." : "Switch Role"}</span>
                <ChevronDown className="w-3.5 h-3.5 text-slate-300" />
              </button>

              {menuOpen && (
                <div className="absolute right-0 mt-2 w-72 rounded-xl bg-white text-slate-900 shadow-2xl border border-slate-200 py-1.5 z-50">
                  <div className="px-3.5 py-2 border-b border-slate-100">
                    <div className="text-[10px] font-extrabold uppercase tracking-wider text-slate-400">
                      Role-Scoped JWT Switcher
                    </div>
                    <div className="text-[11px] text-slate-500">
                      Issues real server-enforced RBAC session
                    </div>
                  </div>
                  {demoAccounts.map((acct) => {
                    const isCurrent = acct.role === user.role;
                    return (
                      <button
                        key={acct.role}
                        type="button"
                        disabled={switchingRole}
                        onClick={() => handleSelectRole(acct.role)}
                        className={`w-full text-left px-3.5 py-2.5 flex items-start justify-between gap-2.5 hover:bg-slate-50 transition ${
                          isCurrent ? "bg-teal-50/60" : ""
                        }`}
                      >
                        <div className="flex items-start gap-2.5">
                          <div className="mt-0.5 shrink-0">{ROLE_MENU_ICONS[acct.role]}</div>
                          <div>
                            <div className="text-xs font-bold text-slate-900">
                              {acct.title_badge}
                            </div>
                            <div className="text-[11px] text-slate-500 leading-snug mt-0.5">
                              {acct.role === "cm"
                                ? "Construction Mode (cost margins hidden)"
                                : acct.role === "procurement"
                                ? "Procurement Mode (PO lead times & claims)"
                                : "Full PM Mode (Cost, Review Gate & Exports)"}
                            </div>
                          </div>
                        </div>
                        {isCurrent && <Check className="w-4 h-4 text-teal-600 shrink-0 mt-0.5" />}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          ) : (
            <div className="flex items-center gap-2">
              {user.auth_provider !== "entra" && (
                <button
                  type="button"
                  onClick={() => setPasswordModalOpen(true)}
                  title="Change Password"
                  className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold text-slate-200 transition border border-white/10"
                >
                  <KeyRound className="w-3.5 h-3.5 text-cyan-300" />
                  <span className="hidden sm:inline">Password</span>
                </button>
              )}
              <button
                type="button"
                onClick={handleLogout}
                title="Sign Out"
                className="flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/20 text-xs font-semibold text-slate-200 transition border border-white/10"
              >
                <LogOut className="w-3.5 h-3.5" />
                <span>Sign Out</span>
              </button>
            </div>
          )}
        </div>
      </div>
      <ChangePasswordModal
        open={passwordModalOpen}
        onClose={() => setPasswordModalOpen(false)}
      />
    </header>
  );
};
