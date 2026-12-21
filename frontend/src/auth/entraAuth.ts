import type { AuthConfigResponse } from "../types/planie";

type MsalInstance = import("@azure/msal-browser").PublicClientApplication;

let msalInstancePromise: Promise<MsalInstance> | null = null;
let lastClientId: string | null = null;

function resolveEntraClientConfig(cfg: AuthConfigResponse): {
  clientId: string;
  tenantId: string;
  apiScope: string;
} | null {
  const clientId = cfg.entra_client_id || import.meta.env.VITE_ENTRA_CLIENT_ID || "";
  const tenantId = cfg.entra_tenant_id || import.meta.env.VITE_ENTRA_TENANT_ID || "";
  const apiScope =
    cfg.entra_api_scope ||
    import.meta.env.VITE_ENTRA_API_SCOPE ||
    (clientId ? `api://${clientId}/access_as_user` : "");

  if (!clientId || !tenantId || !apiScope) {
    return null;
  }
  return { clientId, tenantId, apiScope };
}

export async function initEntra(cfg: AuthConfigResponse): Promise<MsalInstance | null> {
  const resolved = resolveEntraClientConfig(cfg);
  if (!resolved) return null;

  if (msalInstancePromise && lastClientId === resolved.clientId) {
    return msalInstancePromise;
  }

  lastClientId = resolved.clientId;
  msalInstancePromise = (async () => {
    const { PublicClientApplication } = await import("@azure/msal-browser");
    const app = new PublicClientApplication({
      auth: {
        clientId: resolved.clientId,
        authority: `https://login.microsoftonline.com/${resolved.tenantId}`,
        redirectUri: `${window.location.origin}/login`,
      },
      cache: {
        cacheLocation: "sessionStorage",
      },
    });
    await app.initialize();
    return app;
  })();

  return msalInstancePromise;
}

export async function handleEntraRedirect(cfg: AuthConfigResponse): Promise<string | null> {
  const resolved = resolveEntraClientConfig(cfg);
  if (!resolved) return null;

  const app = await initEntra(cfg);
  if (!app) return null;

  const result = await app.handleRedirectPromise();
  if (result?.accessToken) {
    return result.accessToken;
  }

  const accounts = app.getAllAccounts();
  if (accounts.length > 0 && window.location.search.includes("code=")) {
    try {
      const silent = await app.acquireTokenSilent({
        account: accounts[0],
        scopes: [resolved.apiScope],
      });
      return silent.accessToken || null;
    } catch {
      return null;
    }
  }
  return null;
}

export async function loginWithEntraRedirect(cfg: AuthConfigResponse): Promise<void> {
  const resolved = resolveEntraClientConfig(cfg);
  if (!resolved) {
    throw new Error("Microsoft Entra ID SSO is not configured.");
  }
  const app = await initEntra(cfg);
  if (!app) {
    throw new Error("Unable to initialize Microsoft Entra ID client.");
  }
  await app.loginRedirect({
    scopes: [resolved.apiScope],
  });
}

export async function logoutEntra(cfg: AuthConfigResponse): Promise<void> {
  const resolved = resolveEntraClientConfig(cfg);
  if (!resolved) return;

  const app = await initEntra(cfg);
  if (!app) return;

  const accounts = app.getAllAccounts();
  if (accounts.length === 0) return;

  await app.logoutRedirect({
    account: accounts[0],
    postLogoutRedirectUri: `${window.location.origin}/login`,
  });
}
