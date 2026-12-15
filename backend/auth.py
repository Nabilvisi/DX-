from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
import time
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import httpx
import jwt
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import get_db
from backend.models import User
from backend.schemas import DemoAccountInfo, RoleType, UserResponse, ViewModeType

security = HTTPBearer(auto_error=False)

ROLE_ALLOWED_MODES: dict[RoleType, list[ViewModeType]] = {
    "pm": ["pm", "construction", "procurement"],
    "cm": ["construction"],
    "procurement": ["procurement"],
}

ROLE_DEFAULT_MODE: dict[RoleType, ViewModeType] = {
    "pm": "pm",
    "cm": "construction",
    "procurement": "procurement",
}

ROLE_TITLE_BADGES: dict[RoleType, str] = {
    "pm": "Project Manager",
    "cm": "Construction Manager",
    "procurement": "Procurement Lead",
}

ROLE_PRIORITY: list[RoleType] = ["pm", "procurement", "cm"]

DEMO_USERS_SEED: list[dict[str, str]] = [
    {
        "email": "pm@shimizu-dx.com",
        "password": "planie2026",
        "full_name": "Project Manager",
        "role": "pm",
        "title_badge": "Project Manager",
        "department": "Engineering Dept – Jakarta HQ (DXpedition)",
        "description": "Full access to Project Management Mode: Schedule, Equipment, Manpower, Preliminary Cost, Cash Flow, Human Review Sign-Off & Final PPTX Export.",
    },
    {
        "email": "cm@shimizu-dx.com",
        "password": "planie2026",
        "full_name": "Construction Manager",
        "role": "cm",
        "title_badge": "Construction Manager",
        "department": "Engineering Dept – Jakarta HQ (DXpedition)",
        "description": "Operational access to Construction Mode: S-Curve, Work Packages, Equipment Gantt, Site Office Logistics & Manpower (commercial margins hidden).",
    },
    {
        "email": "procurement@shimizu-dx.com",
        "password": "planie2026",
        "full_name": "Procurement Lead",
        "role": "procurement",
        "title_badge": "Procurement Lead",
        "department": "Engineering Dept – Jakarta HQ (DXpedition)",
        "description": "Commercial supply access to Procurement Mode: S-Curve, Monthly Progress Claims, Long-Lead Equipment/Material Lead Times & Cash Flow Schedule.",
    },
]


def hash_password(password: str, salt: str | None = None) -> str:
    salt_val = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt_val}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or stored_hash.startswith("!"):
        return False
    try:
        algo, salt_val, hex_digest = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        candidate = hash_password(password, salt=salt_val)
        return secrets.compare_digest(candidate, stored_hash)
    except ValueError:
        return False


def create_access_token(user: User, provider: str = "local") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "prov": provider,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.JWT_EXPIRE_HOURS)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def build_user_response(user: User) -> UserResponse:
    role: RoleType = user.role  # type: ignore[assignment]
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=role,
        title_badge=user.title_badge,
        department=user.department,
        allowed_modes=ROLE_ALLOWED_MODES.get(role, ["construction"]),
        default_mode=ROLE_DEFAULT_MODE.get(role, "construction"),
        auth_provider=getattr(user, "auth_provider", "local") or "local",
    )


LEGACY_DEMO_PERSONAL_NAMES: set[str] = {
    "Nabil Visi Samawi",
    "Astiti Dana Oktaviani",
    "Shafa Nabiila Putri Melson",
}


def seed_demo_users(db: Session) -> None:
    if settings.effective_auth_mode == "entra":
        return
    for item in DEMO_USERS_SEED:
        existing = db.query(User).filter(User.email == item["email"]).first()
        if not existing:
            db.add(
                User(
                    email=item["email"],
                    full_name=item["full_name"],
                    password_hash=hash_password(item["password"]),
                    role=item["role"],
                    title_badge=item["title_badge"],
                    department=item["department"],
                    auth_provider="local",
                )
            )
        elif existing.auth_provider == "local" and existing.full_name in LEGACY_DEMO_PERSONAL_NAMES:
            existing.full_name = item["full_name"]
            existing.title_badge = item["title_badge"]
    db.commit()


def list_demo_accounts() -> list[DemoAccountInfo]:
    if settings.effective_auth_mode == "entra":
        return []
    items: list[DemoAccountInfo] = []
    for item in DEMO_USERS_SEED:
        role: RoleType = item["role"]  # type: ignore[assignment]
        items.append(
            DemoAccountInfo(
                email=item["email"],
                password_hint=item["password"],
                full_name=item["full_name"],
                role=role,
                title_badge=item["title_badge"],
                department=item["department"],
                allowed_modes=ROLE_ALLOWED_MODES[role],
                default_mode=ROLE_DEFAULT_MODE[role],
                description=item["description"],
            )
        )
    return items


class EntraTokenVerifier:
    """Validates Microsoft Entra ID RS256 JWT tokens against OpenID JWKS keys."""

    def __init__(self) -> None:
        self._jwks: dict[str, dict[str, Any]] = {}
        self._fetched_at: float = 0.0
        self._tenant_cached: str | None = None

    def reset_cache(self) -> None:
        self._jwks = {}
        self._fetched_at = 0.0
        self._tenant_cached = None

    def _fetch_jwks(self) -> list[dict[str, Any]]:
        url = f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}/discovery/v2.0/keys"
        resp = httpx.get(url, timeout=10.0)
        resp.raise_for_status()
        return list(resp.json().get("keys", []))

    def _get_key_for_kid(self, kid: str) -> Any:
        now_m = time.monotonic()
        if (
            self._tenant_cached != settings.ENTRA_TENANT_ID
            or (now_m - self._fetched_at) > 3600
            or kid not in self._jwks
        ):
            keys = self._fetch_jwks()
            self._jwks = {str(k["kid"]): k for k in keys if "kid" in k}
            self._fetched_at = now_m
            self._tenant_cached = settings.ENTRA_TENANT_ID

        jwk_data = self._jwks.get(kid)
        if not jwk_data:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Entra ID signing key not found.",
            )
        return jwt.PyJWK(jwk_data).key

    def verify(self, token: str) -> dict[str, Any]:
        if not settings.entra_configured:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Microsoft Entra ID is not configured on this server.",
            )
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if not kid:
                raise HTTPException(status_code=401, detail="Entra token missing key ID (kid).")
            key = self._get_key_for_kid(str(kid))
            audiences = [
                aud
                for aud in [
                    settings.ENTRA_AUDIENCE,
                    f"api://{settings.ENTRA_CLIENT_ID}",
                    settings.ENTRA_CLIENT_ID,
                ]
                if aud
            ]
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=audiences,
                options={"verify_iss": False},
            )
            allowed_issuers = {
                f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}/v2.0",
                f"https://sts.windows.net/{settings.ENTRA_TENANT_ID}/",
            }
            if claims.get("iss") not in allowed_issuers:
                raise HTTPException(status_code=401, detail="Entra token issuer mismatch.")
            return claims
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid Microsoft Entra ID token ({type(exc).__name__}).",
            ) from exc


entra_verifier = EntraTokenVerifier()


def reset_entra_cache() -> None:
    entra_verifier.reset_cache()


def resolve_entra_role(claims: dict[str, Any]) -> RoleType:
    try:
        role_map = json.loads(settings.ENTRA_ROLE_MAP_JSON or "{}")
    except json.JSONDecodeError:
        role_map = {}

    raw_claims: list[str] = []
    for key in ("roles", "groups"):
        val = claims.get(key)
        if isinstance(val, list):
            raw_claims.extend(str(v) for v in val)
        elif isinstance(val, str):
            raw_claims.append(val)

    matched_roles: set[RoleType] = set()
    for token_role in raw_claims:
        mapped = role_map.get(token_role)
        if mapped in ("pm", "cm", "procurement"):
            matched_roles.add(mapped)

    for candidate in ROLE_PRIORITY:
        if candidate in matched_roles:
            return candidate

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No PLANIE role assigned in Entra ID.",
    )


def provision_entra_user(db: Session, claims: dict[str, Any], role: RoleType) -> User:
    oid = str(claims.get("oid") or claims.get("sub") or "").strip() or None
    email = str(
        claims.get("preferred_username")
        or claims.get("upn")
        or claims.get("email")
        or (f"{oid}@entra.local" if oid else "")
    ).strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Entra token missing user email/oid claim.")

    full_name = str(claims.get("name") or email.split("@")[0]).strip()
    title_badge = ROLE_TITLE_BADGES.get(role, "Project Manager")

    user: User | None = None
    if oid:
        user = db.query(User).filter(User.entra_oid == oid).first()
    if not user:
        user = db.query(User).filter(User.email == email).first()

    if user:
        user.email = email
        user.full_name = full_name
        user.role = role
        user.title_badge = title_badge
        user.auth_provider = "entra"
        if oid:
            user.entra_oid = oid
    else:
        user = User(
            email=email,
            full_name=full_name,
            password_hash="!entra-sso",
            role=role,
            title_badge=title_badge,
            department="Shimizu Microsoft Entra ID",
            auth_provider="entra",
            entra_oid=oid,
        )
        db.add(user)

    db.commit()
    db.refresh(user)
    return user


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in to PLANIE.",
        )

    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
        alg = str(header.get("alg", "HS256")).upper()
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed bearer token.",
        ) from exc

    if alg == "RS256":
        if settings.effective_auth_mode not in ("entra", "hybrid") or not settings.entra_configured:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Entra ID authentication is not enabled.",
            )
        claims = entra_verifier.verify(token)
        role = resolve_entra_role(claims)
        return provision_entra_user(db, claims, role)

    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        if settings.effective_auth_mode == "entra" and payload.get("prov") != "entra":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Local session tokens are disabled when AUTH_MODE=entra.",
            )
        user_id = int(payload["sub"])
    except HTTPException:
        raise
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token.",
        ) from exc

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found.",
        )
    return user


def require_pm_user(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    if current_user.role != "pm":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Project Managers / Tender PMs are authorized to perform this action.",
        )
    return current_user
