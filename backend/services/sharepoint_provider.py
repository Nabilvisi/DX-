from __future__ import annotations

from abc import ABC, abstractmethod
from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import time
from typing import Any

import httpx

from backend.config import PLANIE_ROOT, settings

logger = logging.getLogger("planie.sharepoint")

SIMILARITY_WEIGHTS: dict[str, float] = {
    "building_type": 0.56,
    "log_gfa": 0.29,
    "duration": 0.15,
}

RELATED_PROJECT_TYPES: dict[str, set[str]] = {
    "high_rise_commercial": {"mixed_use", "residential"},
    "mixed_use": {"high_rise_commercial", "residential"},
    "residential": {"high_rise_commercial", "mixed_use"},
    "industrial_factory": {"infrastructure"},
    "infrastructure": {"industrial_factory"},
}

BUILDING_TYPE_ALIASES: dict[str, str] = {
    "high_rise_commercial": "high_rise_commercial",
    "commercial high-rise": "high_rise_commercial",
    "high rise commercial": "high_rise_commercial",
    "commercial": "high_rise_commercial",
    "office": "high_rise_commercial",
    "office tower": "high_rise_commercial",
    "mixed_use": "mixed_use",
    "mixed use": "mixed_use",
    "mixed-use": "mixed_use",
    "residential": "residential",
    "apartment": "residential",
    "residential high-rise": "residential",
    "industrial_factory": "industrial_factory",
    "industrial": "industrial_factory",
    "factory": "industrial_factory",
    "manufacturing": "industrial_factory",
    "infrastructure": "infrastructure",
    "data center": "infrastructure",
    "datacenter": "infrastructure",
    "infrastructure / data center": "infrastructure",
    "institutional_hospital": "high_rise_commercial",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_building_type(raw: Any) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    key = raw.strip().lower()
    if key in BUILDING_TYPE_ALIASES:
        return BUILDING_TYPE_ALIASES[key]
    for alias, canonical in BUILDING_TYPE_ALIASES.items():
        if alias in key:
            return canonical
    return None


def _get_ci(fields: dict[str, Any], *aliases: str) -> Any:
    lower_map = {str(k).strip().lower(): v for k, v in fields.items()}
    for alias in aliases:
        val = lower_map.get(alias.lower())
        if val is not None and str(val).strip() != "":
            return val
    return None


class SharePointDataProvider(ABC):
    """Repository abstraction for Shimizu's Historical Project Data Bank."""

    source: str = "local_json_mirror"
    last_sync_status: str = "LOCAL_FALLBACK"
    last_sync_at: datetime | None = None
    last_error: str | None = None
    record_count: int = 0

    @abstractmethod
    def get_repository_metadata(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def list_projects(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def refresh(self, force: bool = False) -> dict[str, Any]:
        projects = self.list_projects()
        self.record_count = len(projects)
        self.last_sync_at = _utcnow()
        return {
            "status": self.last_sync_status,
            "source": self.source,
            "record_count": self.record_count,
            "synced_at": self.last_sync_at,
            "error_class": self.last_error,
            "detail": getattr(self, "sync_detail", ""),
        }

    def warm_up(self) -> None:
        try:
            self.refresh(force=False)
        except Exception as exc:
            self.last_error = type(exc).__name__
            logger.warning("sharepoint_warmup_failed", extra={"error_class": self.last_error})

    def match_benchmarks(
        self,
        project_type: str,
        gfa_sqm: float,
        target_duration_months: int,
        top_k: int = 3,
    ) -> list[dict[str, Any]]:
        projects = self.list_projects()
        scored: list[dict[str, Any]] = []
        safe_gfa = max(gfa_sqm, 500.0)
        safe_dur = max(target_duration_months, 3)

        for proj in projects:
            defaulted = list(proj.get("defaulted_fields") or [])
            defaulted_set = {str(f).strip().lower() for f in defaulted}
            covered_weight = 0.0
            missing_attrs: list[str] = []
            raw_similarity = 0.0

            p_type_raw = proj.get("project_type")
            p_type = str(p_type_raw).strip() if p_type_raw is not None else ""
            if p_type and "project_type" not in defaulted_set:
                if p_type == project_type:
                    type_score = 1.0
                elif p_type in RELATED_PROJECT_TYPES.get(project_type, set()):
                    type_score = 0.78
                else:
                    type_score = 0.45
                raw_similarity += SIMILARITY_WEIGHTS["building_type"] * type_score
                covered_weight += SIMILARITY_WEIGHTS["building_type"]
            else:
                missing_attrs.append("building_type")

            gfa_raw = proj.get("gfa_sqm")
            try:
                bench_gfa_val = float(gfa_raw) if gfa_raw is not None else 0.0
            except (TypeError, ValueError):
                bench_gfa_val = 0.0
            if bench_gfa_val > 0 and "gfa_sqm" not in defaulted_set:
                bench_gfa = max(bench_gfa_val, 500.0)
                log_ratio = math.log(safe_gfa / bench_gfa)
                gfa_score = math.exp(-0.5 * ((log_ratio / 0.55) ** 2))
                raw_similarity += SIMILARITY_WEIGHTS["log_gfa"] * gfa_score
                covered_weight += SIMILARITY_WEIGHTS["log_gfa"]
            else:
                missing_attrs.append("log_gfa")

            dur_raw = proj.get("actual_duration_months")
            try:
                bench_dur_val = float(dur_raw) if dur_raw is not None else 0.0
            except (TypeError, ValueError):
                bench_dur_val = 0.0
            if bench_dur_val > 0 and "actual_duration_months" not in defaulted_set:
                bench_dur = max(bench_dur_val, 3.0)
                dur_score = math.exp(-0.5 * (((safe_dur - bench_dur) / 9.0) ** 2))
                raw_similarity += SIMILARITY_WEIGHTS["duration"] * dur_score
                covered_weight += SIMILARITY_WEIGHTS["duration"]
            else:
                missing_attrs.append("duration")

            weight_coverage = round(covered_weight * 100.0, 1)
            # Never renormalize raw_similarity when an attribute is missing.
            if weight_coverage >= 100.0:
                similarity_pct = round(min(99.0, max(35.0, raw_similarity * 100.0)), 1)
            else:
                similarity_pct = round(min(99.0, max(0.0, raw_similarity * 100.0)), 1)

            low_similarity = (similarity_pct < 70.0) or (weight_coverage < 70.0)
            if low_similarity:
                match_quality = "weak"
            elif similarity_pct >= 85.0:
                match_quality = "strong"
            else:
                match_quality = "moderate"

            enriched = dict(proj)
            enriched["similarity_pct"] = similarity_pct
            enriched["weight"] = round(raw_similarity ** 2, 4)
            enriched["weight_coverage"] = weight_coverage
            enriched["missing_similarity_attributes"] = missing_attrs
            enriched["low_similarity_flag"] = "LESS SIMILAR - PM Review" if low_similarity else None
            enriched["match_flag"] = "LESS SIMILAR - PM Review" if low_similarity else "SIMILAR"
            enriched["match_quality"] = match_quality
            enriched["is_weak_match"] = low_similarity
            enriched["defaulted_fields"] = defaulted
            enriched["has_defaulted_fields"] = len(defaulted) > 0
            enriched["provenance_status"] = str(proj.get("provenance_status") or "seed_reference")
            scored.append(enriched)

        scored.sort(key=lambda item: item["similarity_pct"], reverse=True)
        return scored[:top_k]


class LocalJsonSharePointProvider(SharePointDataProvider):
    """Default offline-ready provider backed by historical_projects.json and optional Local/OneDrive Excel sync."""

    def __init__(self, json_path: Path | None = None) -> None:
        self.json_path = json_path or settings.HISTORICAL_JSON_PATH
        self.source = "local_json_mirror"
        self.last_sync_status = "LOCAL_FALLBACK"
        self.last_sync_at = None
        self.last_error = None
        self.record_count = 0
        self.sync_detail = ""
        self._cached_excel_projects: list[dict[str, Any]] | None = None
        self._cached_excel_path: str | None = None

    def _load(self) -> dict[str, Any]:
        with self.json_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def _resolve_local_excel_path(self) -> Path | None:
        raw = (settings.LOCAL_BENCHMARK_XLSX_PATH or "").strip()
        if not raw:
            return None
        p = Path(raw)
        if not p.is_absolute():
            p = PLANIE_ROOT / p
        return p

    def refresh(self, force: bool = False) -> dict[str, Any]:
        json_projects = list(self._load().get("projects", []))
        excel_path = self._resolve_local_excel_path()

        if excel_path is None:
            self._cached_excel_projects = None
            self._cached_excel_path = None
            self.source = "local_json_mirror"
            self.last_sync_status = "LOCAL_FALLBACK"
            self.last_error = None
            self.record_count = len(json_projects)
            self.last_sync_at = _utcnow()
            self.sync_detail = f"Using local historical_projects.json mirror ({self.record_count} regional Shimizu benchmarks)."
        else:
            if (
                not force
                and self._cached_excel_projects is not None
                and self._cached_excel_path == str(excel_path)
            ):
                self.record_count = len(self._cached_excel_projects)
                self.last_sync_at = self.last_sync_at or _utcnow()
            else:
                try:
                    from backend.scripts.import_benchmarks import (
                        merge_benchmark_rows,
                        parse_and_validate_excel_rows,
                    )

                    validated = parse_and_validate_excel_rows(excel_path)
                    merged, stats = merge_benchmark_rows(validated, base_projects=json_projects)
                    self._cached_excel_projects = merged
                    self._cached_excel_path = str(excel_path)
                    self.source = "local_excel_sync"
                    self.last_sync_status = "LOCAL_FALLBACK"
                    self.last_error = None
                    self.record_count = len(merged)
                    self.last_sync_at = _utcnow()
                    self.sync_detail = (
                        f"Synced {self.record_count} benchmarks from local/OneDrive Excel "
                        f"({excel_path.name}; +{stats['inserted']} new, {stats['updated']} updated)."
                    )
                except Exception as exc:
                    self._cached_excel_projects = None
                    self._cached_excel_path = str(excel_path)
                    self.source = "local_json_mirror"
                    self.last_sync_status = "LOCAL_FALLBACK"
                    self.last_error = type(exc).__name__
                    self.record_count = len(json_projects)
                    self.last_sync_at = _utcnow()
                    self.sync_detail = (
                        f"Local Excel sync failed ({excel_path.name}: {str(exc)[:140]}); "
                        f"fell back to historical_projects.json ({self.record_count} benchmarks)."
                    )
                    logger.warning(
                        "local_excel_benchmark_fallback",
                        extra={"error_class": self.last_error, "path": str(excel_path)},
                    )

        return {
            "status": self.last_sync_status,
            "source": self.source,
            "record_count": self.record_count,
            "synced_at": self.last_sync_at,
            "error_class": self.last_error,
            "detail": self.sync_detail,
        }

    def get_repository_metadata(self) -> dict[str, Any]:
        payload = self._load()
        meta = dict(payload.get("repository_metadata", {}))
        meta["connector_mode"] = (
            "local_excel_onedrive_sync" if self.source == "local_excel_sync" else "local_sharepoint_mirror"
        )
        meta["live_graph_configured"] = False
        meta["sync_status"] = self.last_sync_status
        meta["sync_detail"] = self.sync_detail
        meta["last_error"] = self.last_error
        return meta

    def list_projects(self) -> list[dict[str, Any]]:
        excel_path = self._resolve_local_excel_path()
        if excel_path is not None:
            if (
                self._cached_excel_projects is not None
                and self._cached_excel_path == str(excel_path)
            ):
                return list(self._cached_excel_projects)
            self.refresh(force=True)
            if self._cached_excel_projects is not None:
                return list(self._cached_excel_projects)

        payload = self._load()
        projects = list(payload.get("projects", []))
        self.record_count = len(projects)
        if self.last_sync_at is None:
            self.last_sync_at = _utcnow()
        return projects


class MicrosoftGraphSharePointProvider(SharePointDataProvider):
    """Microsoft Graph REST connector for SharePoint Lists, with resilient caching & fallback."""

    def __init__(
        self,
        http_client: httpx.Client | None = None,
        fallback: LocalJsonSharePointProvider | None = None,
    ) -> None:
        self.fallback = fallback or LocalJsonSharePointProvider()
        self._external_client = http_client
        self.source = "microsoft_graph"
        self.last_sync_status = "LOCAL_FALLBACK"
        self.last_sync_at = None
        self.last_error = None
        self.record_count = 0

        self._token: str | None = None
        self._token_expires_at: float = 0.0
        self._cached_projects: list[dict[str, Any]] | None = None
        self._cached_at_monotonic: float = 0.0
        self._defaults_by_type: dict[str, dict[str, Any]] | None = None

    def _get_client(self) -> tuple[httpx.Client, bool]:
        if self._external_client is not None:
            return self._external_client, False
        return httpx.Client(timeout=12.0), True

    def _canonical_defaults(self, project_type: str) -> dict[str, Any]:
        if self._defaults_by_type is None:
            local_projects = self.fallback.list_projects()
            mapping: dict[str, dict[str, Any]] = {}
            for lp in local_projects:
                pt = str(lp.get("project_type", ""))
                if pt and pt not in mapping:
                    mapping[pt] = lp
            if local_projects:
                mapping["_default"] = local_projects[0]
            self._defaults_by_type = mapping

        return deepcopy(
            self._defaults_by_type.get(project_type)
            or self._defaults_by_type.get("_default")
            or {}
        )

    def _request_with_retry(self, client: httpx.Client, method: str, url: str, **kwargs: Any) -> httpx.Response:
        max_attempts = max(1, int(settings.SHAREPOINT_MAX_RETRIES))
        base_delay = max(0.0, float(settings.SHAREPOINT_RETRY_BASE_SECONDS))
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            try:
                resp = client.request(method, url, **kwargs)
                if resp.status_code == 429 or resp.status_code >= 500:
                    if attempt < max_attempts - 1:
                        retry_after = resp.headers.get("Retry-After")
                        delay = float(retry_after) if retry_after else base_delay * (2**attempt)
                        if delay > 0:
                            time.sleep(delay)
                        continue
                    resp.raise_for_status()
                resp.raise_for_status()
                return resp
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                if attempt < max_attempts - 1 and (exc.response.status_code == 429 or exc.response.status_code >= 500):
                    delay = base_delay * (2**attempt)
                    if delay > 0:
                        time.sleep(delay)
                    continue
                raise
            except httpx.TransportError as exc:
                last_exc = exc
                if attempt < max_attempts - 1:
                    delay = base_delay * (2**attempt)
                    if delay > 0:
                        time.sleep(delay)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _acquire_token(self, client: httpx.Client) -> str:
        now_m = time.monotonic()
        if self._token and now_m < self._token_expires_at:
            return self._token

        token_url = f"https://login.microsoftonline.com/{settings.SHAREPOINT_TENANT_ID}/oauth2/v2.0/token"
        resp = self._request_with_retry(
            client,
            "POST",
            token_url,
            data={
                "client_id": settings.SHAREPOINT_CLIENT_ID,
                "client_secret": settings.SHAREPOINT_CLIENT_SECRET,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
        )
        payload = resp.json()
        token = str(payload["access_token"])
        expires_in = int(payload.get("expires_in", 3600))
        self._token = token
        self._token_expires_at = now_m + max(60, expires_in - 120)
        return token

    def map_sharepoint_item(self, fields: dict[str, Any]) -> dict[str, Any] | None:
        raw_payload = _get_ci(fields, "BenchmarkPayloadJson")
        if raw_payload:
            try:
                parsed = json.loads(str(raw_payload))
                if isinstance(parsed, dict) and parsed.get("gfa_sqm") and parsed.get("project_type"):
                    defaults = self._canonical_defaults(str(parsed["project_type"]))
                    merged = {**defaults, **parsed}
                    return merged
            except Exception:
                return None

        raw_type = _get_ci(fields, "BuildingType", "ProjectType", "project_type")
        project_type = _normalize_building_type(raw_type)
        raw_gfa = _get_ci(fields, "GFA_sqm", "GFA", "GrossFloorArea", "gfa_sqm")
        if not project_type or raw_gfa is None:
            return None
        try:
            gfa_sqm = float(raw_gfa)
        except (TypeError, ValueError):
            return None
        if gfa_sqm <= 0:
            return None

        defaults = self._canonical_defaults(project_type)
        name = str(_get_ci(fields, "Title", "ProjectName", "Name", "name") or "SharePoint Benchmark Project")
        project_code = str(_get_ci(fields, "ProjectCode", "project_code", "ID") or f"SP-{abs(hash(name)) % 10000:04d}")
        dur_raw = _get_ci(fields, "DurationMonths", "ActualDurationMonths", "actual_duration_months")
        actual_duration = int(float(dur_raw)) if dur_raw is not None else int(defaults.get("actual_duration_months", 24))
        unit_cost_raw = _get_ci(fields, "UnitCostUSDPerSqm", "UnitCost", "unit_cost_usd_per_sqm")
        unit_cost = float(unit_cost_raw) if unit_cost_raw is not None else float(defaults.get("unit_cost_usd_per_sqm", 780.0))

        equip_ratios = dict(defaults.get("equipment_ratios", {}))
        tc_raw = _get_ci(fields, "TowerCranes", "TowerCraneCount")
        if tc_raw is not None and float(tc_raw) > 0:
            equip_ratios["sqm_per_tower_crane"] = round(gfa_sqm / float(tc_raw), 1)
        ph_raw = _get_ci(fields, "PassengerHoists", "PassengerHoistCount")
        if ph_raw is not None and float(ph_raw) > 0:
            equip_ratios["sqm_per_passenger_hoist"] = round(gfa_sqm / float(ph_raw), 1)
        cp_raw = _get_ci(fields, "ConcretePumps", "ConcretePumpCount")
        if cp_raw is not None and float(cp_raw) > 0:
            equip_ratios["sqm_per_concrete_pump"] = round(gfa_sqm / float(cp_raw), 1)
        ex_raw = _get_ci(fields, "Excavators", "ExcavatorCount")
        if ex_raw is not None and float(ex_raw) > 0:
            equip_ratios["excavators_per_20k_sqm"] = round(float(ex_raw) / (gfa_sqm / 20000.0), 2)
        mc_raw = _get_ci(fields, "MobileCranes", "MobileCraneCount")
        if mc_raw is not None and float(mc_raw) >= 0:
            equip_ratios["mobile_cranes_base"] = int(float(mc_raw))

        man_bench = dict(defaults.get("manpower_benchmarks", {}))
        peak_raw = _get_ci(fields, "PeakWorkers", "PeakManpower")
        if peak_raw is not None and float(peak_raw) > 0:
            man_bench["peak_workers_per_10k_sqm"] = round(float(peak_raw) / (gfa_sqm / 10000.0), 2)
        csa_raw = _get_ci(fields, "CsaSharePct", "CSA_Share_Pct")
        if csa_raw is not None:
            csa_pct = min(90.0, max(10.0, float(csa_raw)))
            man_bench["csa_share_pct"] = round(csa_pct, 1)
            man_bench["mep_share_pct"] = round(100.0 - csa_pct, 1)

        item = deepcopy(defaults)
        item.update(
            {
                "project_code": project_code,
                "name": name,
                "location": str(_get_ci(fields, "Location", "location") or defaults.get("location", "Indonesia")),
                "project_type": project_type,
                "completion_year": int(float(_get_ci(fields, "CompletionYear", "completion_year") or defaults.get("completion_year", 2025))),
                "gfa_sqm": gfa_sqm,
                "actual_duration_months": max(6, actual_duration),
                "unit_cost_usd_per_sqm": unit_cost,
                "equipment_ratios": equip_ratios,
                "manpower_benchmarks": man_bench,
            }
        )
        prod_raw = _get_ci(fields, "ProductivityIndex", "productivity_index")
        if prod_raw is not None:
            item["productivity_index"] = float(prod_raw)
        return item

    def _fetch_graph_projects(self) -> list[dict[str, Any]]:
        client, should_close = self._get_client()
        try:
            token = self._acquire_token(client)
            next_url: str | None = (
                f"https://graph.microsoft.com/v1.0/sites/{settings.SHAREPOINT_SITE_ID}"
                f"/lists/{settings.SHAREPOINT_LIST_ID}/items?expand=fields&$top=200"
            )
            headers = {"Authorization": f"Bearer {token}"}
            mapped: list[dict[str, Any]] = []
            skipped = 0
            pages = 0

            while next_url and pages < 50:
                pages += 1
                resp = self._request_with_retry(client, "GET", next_url, headers=headers)
                body = resp.json()
                for entry in body.get("value", []):
                    fields = entry.get("fields")
                    if not isinstance(fields, dict):
                        skipped += 1
                        continue
                    norm = self.map_sharepoint_item(fields)
                    if norm is None:
                        skipped += 1
                    else:
                        mapped.append(norm)
                next_url = body.get("@odata.nextLink")

            if skipped:
                logger.info("sharepoint_graph_items_skipped", extra={"skipped": skipped, "loaded": len(mapped)})
            if not mapped:
                raise ValueError("SharePoint list returned zero valid benchmark records.")
            return mapped
        finally:
            if should_close:
                client.close()

    def get_repository_metadata(self) -> dict[str, Any]:
        meta = self.fallback.get_repository_metadata()
        meta["connector_mode"] = "microsoft_graph_sharepoint"
        meta["live_graph_configured"] = True
        meta["sharepoint_site_id"] = settings.SHAREPOINT_SITE_ID
        meta["sync_status"] = self.last_sync_status
        meta["last_sync_at"] = self.last_sync_at.isoformat() if self.last_sync_at else None
        return meta

    def refresh(self, force: bool = False) -> dict[str, Any]:
        now_m = time.monotonic()
        ttl = max(0, int(settings.SHAREPOINT_CACHE_TTL_SECONDS))
        if not force and self._cached_projects is not None and (now_m - self._cached_at_monotonic) < ttl:
            return {
                "status": self.last_sync_status,
                "source": self.source,
                "record_count": len(self._cached_projects),
                "synced_at": self.last_sync_at or _utcnow(),
                "error_class": self.last_error,
            }

        try:
            projects = self._fetch_graph_projects()
            self._cached_projects = projects
            self._cached_at_monotonic = now_m
            self.last_sync_status = "LIVE"
            self.last_error = None
            self.record_count = len(projects)
            self.last_sync_at = _utcnow()
        except httpx.HTTPStatusError as exc:
            err_label = f"HTTP_{exc.response.status_code}"
            self.last_sync_status = "LOCAL_FALLBACK"
            self.last_error = err_label
            self.last_sync_at = _utcnow()
            logger.warning("sharepoint_graph_fallback", extra={"error_class": err_label})
            projects = self.fallback.list_projects()
            self.record_count = len(projects)
        except Exception as exc:
            err_label = type(exc).__name__
            self.last_sync_status = "LOCAL_FALLBACK"
            self.last_error = err_label
            self.last_sync_at = _utcnow()
            logger.warning("sharepoint_graph_fallback", extra={"error_class": err_label})
            projects = self.fallback.list_projects()
            self.record_count = len(projects)

        return {
            "status": self.last_sync_status,
            "source": self.source,
            "record_count": self.record_count,
            "synced_at": self.last_sync_at,
            "error_class": self.last_error,
        }

    def list_projects(self) -> list[dict[str, Any]]:
        now_m = time.monotonic()
        ttl = max(0, int(settings.SHAREPOINT_CACHE_TTL_SECONDS))
        if self._cached_projects is not None and (now_m - self._cached_at_monotonic) < ttl:
            return list(self._cached_projects)

        self.refresh(force=True)
        if self.last_sync_status == "LIVE" and self._cached_projects is not None:
            return list(self._cached_projects)
        return self.fallback.list_projects()


_provider_cache: tuple[tuple[Any, ...], SharePointDataProvider] | None = None


def reset_sharepoint_provider() -> None:
    global _provider_cache
    _provider_cache = None


def get_sharepoint_provider() -> SharePointDataProvider:
    global _provider_cache
    sig = (
        settings.SHAREPOINT_TENANT_ID,
        settings.SHAREPOINT_CLIENT_ID,
        settings.SHAREPOINT_CLIENT_SECRET,
        settings.SHAREPOINT_SITE_ID,
        settings.SHAREPOINT_LIST_ID,
        settings.LOCAL_BENCHMARK_XLSX_PATH,
        str(settings.HISTORICAL_JSON_PATH),
    )
    if _provider_cache is not None and _provider_cache[0] == sig:
        return _provider_cache[1]

    if settings.sharepoint_configured:
        provider: SharePointDataProvider = MicrosoftGraphSharePointProvider()
    else:
        provider = LocalJsonSharePointProvider()
    _provider_cache = (sig, provider)
    return provider
