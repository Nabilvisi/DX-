import React, { createContext, useContext, useEffect, useState } from "react";
import { api, getStoredToken, setStoredToken } from "../api/client";
import { logoutEntra } from "../auth/entraAuth";
import type { AuthConfigResponse, DemoAccountInfo, RoleType, UserInfo } from "../types/planie";

interface AuthContextValue {
  user: UserInfo | null;
  authConfig: AuthConfigResponse | null;
  demoAccounts: DemoAccountInfo[];
  loading: boolean;
  switchingRole: boolean;
  loginWithCredentials: (email: string, password: string) => Promise<UserInfo>;
  loginWithEntraToken: (entraAccessToken: string) => Promise<UserInfo>;
  switchRole: (role: RoleType) => Promise<UserInfo>;
  updateSession: (token: string, nextUser: UserInfo) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [authConfig, setAuthConfig] = useState<AuthConfigResponse | null>(null);
  const [demoAccounts, setDemoAccounts] = useState<DemoAccountInfo[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [switchingRole, setSwitchingRole] = useState<boolean>(false);

  useEffect(() => {
    let active = true;

    const bootstrap = async () => {
      try {
        let cfg: AuthConfigResponse;
        try {
          cfg = await api.getAuthConfig();
        } catch {
          cfg = {
            auth_mode: "local",
            local_login_enabled: false,
            demo_accounts_enabled: false,
            auto_local_session: false,
            entra_enabled: false,
            entra_tenant_id: null,
            entra_client_id: null,
            entra_api_scope: null,
          };
        }
        if (!active) return;
        setAuthConfig(cfg);

        let accounts: DemoAccountInfo[] = [];
        if (cfg.demo_accounts_enabled) {
          accounts = await api.getDemoAccounts().catch(() => []);
          if (!active) return;
          setDemoAccounts(accounts);
        }

        const token = getStoredToken();
        if (token) {
          try {
            const me = await api.getMe();
            if (!active) return;
            setUser(me);
            return;
          } catch {
            setStoredToken(null);
            if (!active) return;
            setUser(null);
          }
        }

        if (cfg.auto_local_session && cfg.local_login_enabled && cfg.demo_accounts_enabled) {
          const pmAcct = accounts.find((a) => a.role === "pm") || accounts[0];
          if (pmAcct) {
            try {
              const res = await api.login(pmAcct.email, pmAcct.password_hint);
              if (!active) return;
              setStoredToken(res.access_token);
              setUser(res.user);
            } catch {
              // ignore auto-session error; user falls back to /login
            }
          }
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };

    bootstrap();
    return () => {
      active = false;
    };
  }, []);

  const loginWithCredentials = async (email: string, password: string): Promise<UserInfo> => {
    const res = await api.login(email, password);
    setStoredToken(res.access_token);
    setUser(res.user);
    return res.user;
  };

  const loginWithEntraToken = async (entraAccessToken: string): Promise<UserInfo> => {
    const res = await api.entraSession(entraAccessToken);
    setStoredToken(res.access_token);
    setUser(res.user);
    return res.user;
  };

  const switchRole = async (role: RoleType): Promise<UserInfo> => {
    setSwitchingRole(true);
    try {
      let accounts = demoAccounts;
      if (accounts.length === 0) {
        accounts = await api.getDemoAccounts();
        setDemoAccounts(accounts);
      }
      const target = accounts.find((a) => a.role === role);
      if (!target) {
        throw new Error(`Role '${role}' is not available.`);
      }
      const res = await api.login(target.email, target.password_hint);
      setStoredToken(res.access_token);
      setUser(res.user);
      return res.user;
    } finally {
      setSwitchingRole(false);
    }
  };

  const updateSession = (token: string, nextUser: UserInfo) => {
    setStoredToken(token);
    setUser(nextUser);
  };

  const logout = () => {
    const isEntraUser = user?.auth_provider === "entra";
    setStoredToken(null);
    setUser(null);
    if (isEntraUser && authConfig?.entra_enabled) {
      void logoutEntra(authConfig).catch(() => {
        // Fallback: local session already cleared
      });
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        authConfig,
        demoAccounts,
        loading,
        switchingRole,
        loginWithCredentials,
        loginWithEntraToken,
        switchRole,
        updateSession,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
