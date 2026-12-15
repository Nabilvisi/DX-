import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  Cpu,
  HardHat,
  Lock,
  ShieldCheck,
  ShoppingBag,
} from "lucide-react";
import { api } from "../api/client";
import { handleEntraRedirect, loginWithEntraRedirect } from "../auth/entraAuth";
import { useAuth } from "../context/AuthContext";
import type { DemoAccountInfo } from "../types/planie";

const ROLE_ICONS: Record<string, React.ReactNode> = {
  pm: <ShieldCheck className="w-5 h-5 text-teal-600" />,
  cm: <HardHat className="w-5 h-5 text-blue-600" />,
  procurement: <ShoppingBag className="w-5 h-5 text-purple-600" />,
};

export const LoginPage: React.FC = () => {
  const { user, authConfig, loading, loginWithCredentials, loginWithEntraToken } = useAuth();
  const navigate = useNavigate();
  const [demoAccounts, setDemoAccounts] = useState<DemoAccountInfo[]>([]);
  const [email, setEmail] = useState("pm@shimizu-dx.com");
  const [password, setPassword] = useState("planie2026");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      navigate("/configure", { replace: true });
    }
  }, [user, navigate]);

  useEffect(() => {
    if (!authConfig || authConfig.demo_accounts_enabled) {
      api
        .getDemoAccounts()
        .then((list) => setDemoAccounts(list))
        .catch(() => {});
    } else {
      setDemoAccounts([]);
    }
  }, [authConfig]);

  useEffect(() => {
    if (!authConfig?.entra_enabled) return;
    let active = true;
    handleEntraRedirect(authConfig)
      .then(async (entraToken) => {
        if (entraToken && active) {
          setSubmitting(true);
          await loginWithEntraToken(entraToken);
          navigate("/configure", { replace: true });
        }
      })
      .catch((err) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Microsoft Entra SSO sign-in failed.");
        }
      })
      .finally(() => {
        if (active) setSubmitting(false);
      });
    return () => {
      active = false;
    };
  }, [authConfig, loginWithEntraToken, navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await loginWithCredentials(email, password);
      navigate("/configure", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickDemoLogin = async (acct: DemoAccountInfo) => {
    setEmail(acct.email);
    setPassword(acct.password_hint);
    setSubmitting(true);
    setError(null);
    try {
      await loginWithCredentials(acct.email, acct.password_hint);
      navigate("/configure", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quick demo login failed.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleEntraClick = async () => {
    if (!authConfig) return;
    setError(null);
    try {
      await loginWithEntraRedirect(authConfig);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to start Microsoft SSO login.");
    }
  };

  const localEnabled = authConfig?.local_login_enabled ?? true;
  const demoEnabled = authConfig?.demo_accounts_enabled ?? true;
  const showEntraButton = Boolean(
    authConfig?.entra_enabled &&
      !authConfig?.auto_local_session &&
      (authConfig.entra_client_id || import.meta.env.VITE_ENTRA_CLIENT_ID)
  );

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F4F7FA] text-sm font-semibold text-slate-500">
        Initializing PLANIE workspace...
      </div>
    );
  }

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-12 bg-[#F4F7FA]">
      {/* Left Engineering Navy Brand Hero */}
      <div className="lg:col-span-5 bg-blueprint-navy text-white p-8 sm:p-12 flex flex-col justify-between">
        <div>
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 border border-cyan-400/30 text-cyan-300 text-xs font-semibold">
            <span>Shimizu Corporation Indonesia • Engineering &amp; Planning Dept.</span>
          </div>

          <div className="mt-8 flex items-center gap-3.5">
            <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-teal-400 to-blue-600 flex items-center justify-center shadow-lg">
              <Cpu className="w-7 h-7 text-white" />
            </div>
            <div>
              <h1 className="text-3xl font-extrabold tracking-tight">
                <span>PLAN</span>
                <span className="text-cyan-400">IE</span>
                <span className="ml-2 text-xs font-bold px-2 py-0.5 rounded bg-white/10 text-cyan-200 align-middle">
                  v2.0
                </span>
              </h1>
              <p className="text-xs text-slate-300 font-medium">
                Derived from <strong>PLAN</strong> + <strong>GENIE</strong>
              </p>
            </div>
          </div>

          <h2 className="mt-6 text-2xl sm:text-3xl font-bold leading-snug">
            Turn consultant PDFs, CAD drawings &amp; MS Project schedules into client-ready
            planning decks.
          </h2>
          <p className="mt-3 text-sm text-slate-300 leading-relaxed">
            <em>Planning from Our Root:</em> transforming Shimizu&apos;s historical SharePoint
            project data into instant organizational intelligence — cutting technical estimation
            time by <strong>90%</strong> with <strong>30% higher benchmark accuracy</strong>.
          </p>

          <div className="mt-8 space-y-3">
            {[
              "Automated Schedule S-Curve, WBS Task Editor, Equipment Gantt, Manpower & Cash Flow",
              "Enterprise RBAC & Microsoft Entra ID SSO (PM, Construction, Procurement Modes)",
              "Mandatory Human-in-the-Loop PM Review Gate & 1-Click PowerPoint (.pptx)",
            ].map((feat) => (
              <div key={feat} className="flex items-start gap-2.5 text-xs text-slate-200">
                <CheckCircle2 className="w-4 h-4 text-teal-400 shrink-0 mt-0.5" />
                <span>{feat}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="pt-8 border-t border-white/10 text-xs text-slate-400">
          <div className="font-semibold text-slate-300">Engineering &amp; Planning Systems — Jakarta HQ</div>
          <div>Passing on Kisuke Spirit | Craftsmanship &amp; Engineering Intelligence</div>
        </div>
      </div>

      {/* Right Login & Quick-Switch Role Panel */}
      <div className="lg:col-span-7 flex items-center justify-center p-6 sm:p-12">
        <div className="w-full max-w-xl space-y-6">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-5">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-xl font-extrabold text-slate-900">Sign in to PLANIE</h2>
                <p className="text-xs text-slate-500 mt-1">
                  Verify engineering credentials and role-based workspace permissions
                </p>
              </div>
              <div className="p-2.5 rounded-xl bg-slate-100 text-slate-600">
                <Lock className="w-5 h-5" />
              </div>
            </div>

            {error && (
              <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-medium">
                {error}
              </div>
            )}

            {showEntraButton && (
              <button
                type="button"
                disabled={submitting}
                onClick={handleEntraClick}
                className="w-full py-2.5 px-4 rounded-xl bg-teal-600 hover:bg-teal-700 text-white text-sm font-bold flex items-center justify-center gap-2 shadow-sm transition disabled:opacity-50"
              >
                <Building2 className="w-4 h-4" />
                <span>Sign in with Shimizu Microsoft Account (SSO)</span>
              </button>
            )}

            {localEnabled && (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Corporate Email
                  </label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                  />
                </div>

                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">Password</label>
                  <input
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                  />
                </div>

                <button
                  type="submit"
                  disabled={submitting}
                  className="w-full py-2.5 px-4 rounded-xl bg-[#0B1B3A] hover:bg-[#132B5E] text-white text-sm font-bold flex items-center justify-center gap-2 shadow-sm transition disabled:opacity-50"
                >
                  <span>{submitting ? "Verifying Credentials..." : "Sign In to Workspace"}</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
              </form>
            )}
          </div>

          {/* Quick-Switch Demo Accounts */}
          {demoEnabled && demoAccounts.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  1-Click Demo Role Switcher (Evaluator Testing)
                </h3>
                <span className="text-[11px] text-slate-400">Password: planie2026</span>
              </div>

              <div className="grid grid-cols-1 gap-3">
                {demoAccounts.map((acct) => (
                  <button
                    key={acct.email}
                    type="button"
                    disabled={submitting}
                    onClick={() => handleQuickDemoLogin(acct)}
                    className="text-left bg-white hover:bg-teal-50/40 rounded-xl border border-slate-200 hover:border-teal-400 p-4 shadow-sm transition group flex items-start justify-between gap-3"
                  >
                    <div className="flex items-start gap-3">
                      <div className="p-2 rounded-lg bg-slate-100 group-hover:bg-white transition shrink-0">
                        {ROLE_ICONS[acct.role]}
                      </div>
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-slate-900">
                            {acct.title_badge}
                          </span>
                          {acct.full_name !== acct.title_badge && (
                            <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                              {acct.full_name}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                          {acct.description}
                        </p>
                      </div>
                    </div>
                    <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-teal-600 shrink-0 mt-1" />
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
