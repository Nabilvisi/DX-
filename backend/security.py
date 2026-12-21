from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path
import threading
import time
from typing import Any

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
import jwt
from starlette.middleware.base import BaseHTTPMiddleware

from backend.config import settings

ALLOWED_UPLOAD_EXTENSIONS: set[str] = {
    ".pdf",
    ".xlsx",
    ".csv",
    ".xml",
    ".png",
    ".jpg",
    ".jpeg",
    ".dxf",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        return response


class MaxBodySizeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        cl_raw = request.headers.get("content-length")
        if cl_raw:
            try:
                content_length = int(cl_raw)
                max_bytes = int(settings.MAX_UPLOAD_MB * settings.MAX_UPLOAD_FILES * 1024 * 1024)
                if content_length > max_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={"detail": f"Request payload exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB)."},
                    )
            except ValueError:
                pass
        return await call_next(request)


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(window_seconds - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0


rate_limiter = RateLimiter()


def _extract_client_key(request: Request) -> str:
    client_host = request.client.host if request.client else "unknown"
    fwd = request.headers.get("x-forwarded-for")
    if fwd and client_host in settings.trusted_proxy_ips:
        ip = fwd.split(",")[0].strip() or client_host
    else:
        ip = client_host
    user_part = "anon"
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
            if claims.get("sub"):
                user_part = str(claims["sub"])
        except Exception:
            pass
    return f"{ip}:{user_part}"


def rate_limit(bucket: str, limit_getter: Callable[[], int]) -> Callable[[Request], None]:
    def _dependency(request: Request) -> None:
        key = f"{bucket}:{_extract_client_key(request)}"
        allowed, retry_after = rate_limiter.check(key, int(limit_getter()), window_seconds=60.0)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded for {bucket}. Retry after {retry_after}s.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency


def validate_upload(filename: str, raw: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file extension '{ext or 'none'}' for '{filename}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}.",
        )

    max_bytes = int(settings.MAX_UPLOAD_MB * 1024 * 1024)
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File '{filename}' exceeds per-file limit of {settings.MAX_UPLOAD_MB} MB.",
        )

    if ext == ".pdf":
        if not raw.lstrip()[:4] == b"%PDF":
            raise HTTPException(status_code=400, detail=f"File '{filename}' does not have a valid PDF header.")
    elif ext == ".xlsx":
        if not raw[:4] == b"PK\x03\x04":
            raise HTTPException(status_code=400, detail=f"File '{filename}' is not a valid XLSX archive.")
    elif ext == ".png":
        if not raw[:8] == b"\x89PNG\r\n\x1a\n":
            raise HTTPException(status_code=400, detail=f"File '{filename}' is not a valid PNG image.")
    elif ext in (".jpg", ".jpeg"):
        if not raw[:3] == b"\xff\xd8\xff":
            raise HTTPException(status_code=400, detail=f"File '{filename}' is not a valid JPEG image.")
    elif ext == ".xml":
        stripped = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
        if not stripped.startswith(b"<"):
            raise HTTPException(status_code=400, detail=f"File '{filename}' is not valid XML.")
    elif ext == ".csv":
        if b"\x00" in raw:
            raise HTTPException(status_code=400, detail=f"File '{filename}' contains binary NUL bytes and is not valid CSV.")
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            try:
                raw.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise HTTPException(status_code=400, detail=f"File '{filename}' cannot be decoded as text CSV.") from exc
    elif ext == ".dxf":
        if not raw.startswith(b"AutoCAD Binary DXF"):
            head_text = raw[:2048].decode("latin-1", errors="ignore").upper()
            if "SECTION" not in head_text:
                raise HTTPException(status_code=400, detail=f"File '{filename}' does not appear to be a valid DXF drawing.")

    return ext


_FORMULA_PREFIXES = ("=", "+", "-", "@")


def sanitize_spreadsheet_cell(value: Any) -> Any:
    """Neutralize CSV/Excel formula injection on exported string values."""
    if isinstance(value, str) and value:
        stripped = value.lstrip()
        if value[0] in ("\t", "\r") or (stripped and stripped[0] in _FORMULA_PREFIXES):
            return "'" + value
    return value
