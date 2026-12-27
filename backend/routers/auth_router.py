from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.auth import (
    build_user_response,
    create_access_token,
    entra_verifier,
    get_current_user,
    list_demo_accounts,
    provision_entra_user,
    resolve_entra_role,
    verify_password,
)
from backend.config import settings
from backend.database import get_db
from backend.models import User
from backend.schemas import (
    AuthConfigResponse,
    DemoAccountInfo,
    LoginRequest,
    TokenResponse,
    UserResponse,
)
from backend.security import rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])
_entra_bearer = HTTPBearer(auto_error=False)


@router.get("/config", response_model=AuthConfigResponse)
def get_auth_config() -> AuthConfigResponse:
    eff = settings.effective_auth_mode
    entra_ok = settings.entra_configured and eff in ("entra", "hybrid")
    scope = settings.ENTRA_API_SCOPE or (
        f"api://{settings.ENTRA_CLIENT_ID}/access_as_user"
        if settings.ENTRA_CLIENT_ID
        else None
    )
    auto_local = bool(settings.AUTO_LOCAL_SESSION) and settings.AUTH_MODE != "entra" and eff != "entra"
    return AuthConfigResponse(
        auth_mode=eff,
        local_login_enabled=(eff != "entra"),
        demo_accounts_enabled=settings.demo_accounts_active,
        auto_local_session=auto_local,
        entra_enabled=entra_ok,
        entra_tenant_id=settings.ENTRA_TENANT_ID if entra_ok else None,
        entra_client_id=settings.ENTRA_CLIENT_ID if entra_ok else None,
        entra_api_scope=scope if entra_ok else None,
    )


@router.get("/demo-accounts", response_model=list[DemoAccountInfo])
def get_demo_accounts() -> list[DemoAccountInfo]:
    return list_demo_accounts()


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("login", lambda: settings.RATE_LIMIT_LOGIN_PER_MINUTE))],
)
def login(payload: LoginRequest, db: Annotated[Session, Depends(get_db)]) -> TokenResponse:
    if settings.effective_auth_mode == "entra":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local login disabled (AUTH_MODE=entra).",
        )
    email_norm = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email_norm).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_access_token(user, provider="local")
    return TokenResponse(access_token=token, user=build_user_response(user))


@router.post("/entra/session", response_model=TokenResponse)
def exchange_entra_session(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_entra_bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    if not settings.entra_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Entra ID SSO not configured.",
        )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Entra ID Bearer token required.",
        )
    claims = entra_verifier.verify(credentials.credentials)
    role = resolve_entra_role(claims)
    user = provision_entra_user(db, claims, role)
    token = create_access_token(user, provider="entra")
    return TokenResponse(access_token=token, user=build_user_response(user))


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: Annotated[User, Depends(get_current_user)]) -> UserResponse:
    return build_user_response(current_user)
