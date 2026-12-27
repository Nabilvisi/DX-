from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable
import json
from pathlib import Path
import threading
import time
from typing import Any
import uuid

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


def _create_redis_client(redis_url: str) -> Any:
    import redis

    return redis.Redis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
    )


class RateLimiter:
    """Sliding-window rate limiter backed by Redis (atomic MULTI/EXEC) with dev in-memory fallback."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._redis_override: Any | None = None
        self._redis_client: Any | None = None
        self._redis_url_cached: str = ""

    def set_redis_client(self, client: Any | None) -> None:
        with self._lock:
            self._redis_override = client
            if client is None:
                self._redis_client = None
                self._redis_url_cached = ""

    def _get_redis(self) -> Any | None:
        with self._lock:
            if self._redis_override is not None:
                return self._redis_override
            redis_url = (settings.REDIS_URL or "").strip()
            if not redis_url:
                if settings.APP_ENV.lower() == "production" and settings.WEB_CONCURRENCY > 1:
                    raise RuntimeError("REDIS_URL is required in production when WEB_CONCURRENCY > 1.")
                return None
            if self._redis_client is None or self._redis_url_cached != redis_url:
                self._redis_client = _create_redis_client(redis_url)
                self._redis_url_cached = redis_url
            return self._redis_client

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            client = self._redis_override or self._redis_client
        if client is not None:
            try:
                keys = list(client.scan_iter(match="planie:rl:*"))
                if keys:
                    client.delete(*keys)
            except Exception:
                pass

    def _check_redis(
        self,
        client: Any,
        key: str,
        limit: int,
        window_seconds: float,
    ) -> tuple[bool, int]:
        rkey = f"planie:rl:{key}"
        now_ms = int(time.time() * 1000)
        window_ms = max(1000, int(window_seconds * 1000))
        cutoff_ms = now_ms - window_ms
        member = f"{now_ms}:{uuid.uuid4().hex[:8]}"

        pipe = client.pipeline(transaction=True)
        pipe.zremrangebyscore(rkey, 0, cutoff_ms)
        pipe.zadd(rkey, {member: now_ms})
        pipe.zcard(rkey)
        pipe.zrange(rkey, 0, 0, withscores=True)
        pipe.pexpire(rkey, window_ms + 1000)
        results = pipe.execute()

        count_after = int(results[2])
        oldest_entries = results[3] or []
        if count_after > limit:
            client.zrem(rkey, member)
            if oldest_entries:
                oldest_ms = float(oldest_entries[0][1])
                remaining_s = (window_ms - (now_ms - oldest_ms)) / 1000.0
                retry_after = max(1, int(remaining_s) + 1)
            else:
                retry_after = max(1, int(window_seconds))
            return False, retry_after
        return True, 0

    def check(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        client = self._get_redis()
        if client is not None:
            return self._check_redis(client, key, limit, window_seconds)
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


class SharedCache:
    """JSON cache backed by Redis with non-production in-memory TTL fallback."""

    def __init__(self) -> None:
        self._store: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()
        self._redis_override: Any | None = None
        self._redis_client: Any | None = None
        self._redis_url_cached: str = ""

    def set_redis_client(self, client: Any | None) -> None:
        with self._lock:
            self._redis_override = client
            if client is None:
                self._redis_client = None
                self._redis_url_cached = ""

    def _get_redis(self) -> Any | None:
        with self._lock:
            if self._redis_override is not None:
                return self._redis_override
            redis_url = (settings.REDIS_URL or "").strip()
            if not redis_url:
                return None
            if self._redis_client is None or self._redis_url_cached != redis_url:
                self._redis_client = _create_redis_client(redis_url)
                self._redis_url_cached = redis_url
            return self._redis_client

    def get_json(self, key: str) -> Any | None:
        client = self._get_redis()
        if client is not None:
            raw = client.get(f"planie:cache:{key}")
            if raw is None:
                return None
            return json.loads(raw)
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            expires_at, raw = entry
            if now >= expires_at:
                self._store.pop(key, None)
                return None
            return json.loads(raw)

    def set_json(self, key: str, value: Any, ttl_seconds: int = 300) -> None:
        raw = json.dumps(value, default=str)
        client = self._get_redis()
        if client is not None:
            client.set(f"planie:cache:{key}", raw, ex=max(1, int(ttl_seconds)))
            return
        expires_at = time.monotonic() + max(1, int(ttl_seconds))
        with self._lock:
            self._store[key] = (expires_at, raw)

    def delete(self, key: str) -> None:
        client = self._get_redis()
        if client is not None:
            client.delete(f"planie:cache:{key}")
            return
        with self._lock:
            self._store.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._store.clear()
            client = self._redis_override or self._redis_client
        if client is not None:
            try:
                keys = list(client.scan_iter(match="planie:cache:*"))
                if keys:
                    client.delete(*keys)
            except Exception:
                pass


rate_limiter = RateLimiter()
shared_cache = SharedCache()


def _extract_client_key(request: Request) -> str:
    client_host = request.client.host if request.client else "unknown"
    if settings.is_trusted_proxy(client_host):
        cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
        fwd = request.headers.get("x-forwarded-for") or ""
        if cf_ip:
            ip = cf_ip
        elif fwd:
            ip = fwd.split(",")[0].strip() or client_host
        else:
            ip = client_host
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


escape_spreadsheet_formula = sanitize_spreadsheet_cell
