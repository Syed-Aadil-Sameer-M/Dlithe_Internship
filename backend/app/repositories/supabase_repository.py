import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal, TypeVar

import httpx
from postgrest.exceptions import APIError

from app.models.api import (
    ErrorResponse,
    EvidenceRecord,
    JobStatus,
    ResearchRequest,
    StoreProfile,
)
from app.repositories.protocols import SupabaseClientProtocol

logger = logging.getLogger(__name__)

T = TypeVar("T")
RETRY_ATTEMPTS = 3
CACHE_TTL = timedelta(hours=24)
SCHEMA_VERSION = "v1.0"
# Bump this when extraction/detection semantics change. The score config is
# fingerprinted separately so approvals and weight changes also invalidate cache.
CACHE_RULE_VERSION = "store-profile-rules-v1"
RepositoryStatus = Literal["failed", "unavailable"]


class RepositoryError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: RepositoryStatus = "failed",
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class SupabaseRepository:
    def __init__(self, client: SupabaseClientProtocol) -> None:
        self._client = client

    async def get_fresh_cached_profile(self, domain: str) -> StoreProfile | None:
        cache_key = self._cache_key(domain)
        cache_response = await self._execute(
            lambda: (
                self._client.table("cache_entries")
                .select("crawl_id,schema_version,expires_at")
                .eq("cache_key", cache_key)
                .maybe_single()
                .execute()
            )
        )
        cache_row = getattr(cache_response, "data", None)
        if cache_row is None:
            return None
        if not isinstance(cache_row, dict):
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an invalid cache entry.",
            )
        if cache_row.get("schema_version") != SCHEMA_VERSION:
            return None

        try:
            expires_at = datetime.fromisoformat(
                str(cache_row["expires_at"]).replace("Z", "+00:00")
            )
            if expires_at.tzinfo is None:
                raise ValueError("Cache expiry must include a timezone.")
            crawl_id = cache_row["crawl_id"]
            if not isinstance(crawl_id, int) or crawl_id < 1:
                raise ValueError("Cache entry has an invalid crawl identifier.")
        except (KeyError, TypeError, ValueError) as error:
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an invalid cache entry.",
            ) from error

        if expires_at <= datetime.now(timezone.utc):
            return None

        run_response = await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .select("job_id,status,schema_version")
                .eq("id", crawl_id)
                .maybe_single()
                .execute()
            )
        )
        run_row = getattr(run_response, "data", None)
        if not isinstance(run_row, dict):
            return None
        job_id = run_row.get("job_id")
        if (
            run_row.get("status") != "success"
            or run_row.get("schema_version") != SCHEMA_VERSION
            or not isinstance(job_id, str)
            or not job_id
        ):
            return None

        cached_job = await self.get_job_status(job_id)
        if cached_job is None or cached_job.status != "succeeded":
            return None
        return cached_job.result

    async def create_job(
        self,
        status: JobStatus,
        request: ResearchRequest,
        domain: str,
    ) -> None:
        normalized_domain = self._canonical_domain(domain)
        store_response = await self._execute(
            lambda: (
                self._client.table("stores")
                .upsert(
                    {
                        "domain": normalized_domain,
                        "input_url": request.store_url,
                    },
                    on_conflict="domain",
                )
                .select("id")
                .single()
                .execute()
            )
        )
        store_id = self._row_id(store_response, "stores")
        await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .upsert(
                    {
                        "job_id": status.job_id,
                        "store_id": store_id,
                        "status": "pending",
                        "schema_version": status.schema_version,
                        "stage": status.stage,
                        "progress": status.progress,
                        "started_at": status.created_at.isoformat(),
                        "updated_at": status.updated_at.isoformat(),
                    },
                    on_conflict="job_id",
                )
                .execute()
            )
        )

    async def update_job_status(self, status: JobStatus) -> None:
        database_status = {
            "queued": "pending",
            "crawling": "running",
            "processing": "running",
            "succeeded": "success",
            "blocked": "blocked",
            "unavailable": "unavailable",
            "failed": "failed",
        }[status.status]
        completed = status.status in {
            "succeeded",
            "blocked",
            "unavailable",
            "failed",
        }
        error = status.error
        payload: dict[str, object] = {
            "status": database_status,
            "stage": status.stage,
            "progress": status.progress,
            "updated_at": status.updated_at.isoformat(),
            "completed_at": status.updated_at.isoformat() if completed else None,
            "error_code": error.code if error is not None else None,
            "error_message": error.message if error is not None else None,
        }
        await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .update(payload)
                .eq("job_id", status.job_id)
                .execute()
            )
        )

    async def get_job_status(self, job_id: str) -> JobStatus | None:
        response = await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .select(
                    "job_id,status,schema_version,stage,progress,started_at,updated_at,"
                    "error_code,error_message,"
                    "stores(id,domain,input_url,name,category,country_code,platform,"
                    "platform_confidence),"
                    "store_profiles(product_count_estimate,price_min,price_max,"
                    "price_currency,has_email_popup,has_sms_optin,has_discount_offer,"
                    "discount_text_sample,contact_email,contact_name,contact_phone,"
                    "marketing_gap_note,"
                    "source_pages),"
                    "field_evidence(field_key,value,status,source_url,observed_at,method,"
                    "confidence,evidence_note),"
                    "detected_technologies(category,name,confidence,evidence,source_url),"
                    "social_links(platform,url,follower_count,source_url),"
                    "fit_scores(total_score,breakdown,marketing_gap_note,formula_version,"
                    "confidence)"
                )
                .eq("job_id", job_id)
                .maybe_single()
                .execute()
            )
        )
        row = getattr(response, "data", None)
        if row is None:
            return None
        if not isinstance(row, dict):
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an invalid job response.",
            )

        try:
            stage_value = row.get("stage")
            status = {
                "pending": "queued",
                "running": "crawling" if stage_value == "crawl" else "processing",
                "success": "succeeded",
                "blocked": "blocked",
                "unavailable": "unavailable",
                "failed": "failed",
            }.get(row.get("status"))
            if status is None:
                raise RepositoryError(
                    "invalid_database_response",
                    "The database returned an unsupported job status.",
                )
            stage = stage_value if isinstance(stage_value, str) else None
            result = self._profile_from_job_row(row) if status == "succeeded" else None
            error = None
            if status in {"blocked", "unavailable", "failed"}:
                error = ErrorResponse(
                    code=row.get("error_code") or "research_failed",
                    message=row.get("error_message")
                    or "The research job did not complete.",
                    stage=stage,
                )
            return JobStatus(
                schema_version=row.get("schema_version", "v1.0"),
                job_id=row["job_id"],
                status=status,
                stage=stage,
                progress=row.get("progress"),
                created_at=row["started_at"],
                updated_at=row["updated_at"],
                result=result,
                error=error,
            )
        except (KeyError, TypeError, ValueError) as error:
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an invalid job status record.",
            ) from error

    async def persist_profile(self, job_id: str, profile: StoreProfile) -> StoreProfile:
        domain = self._canonical_domain(profile.domain)
        store_payload = {
            "domain": domain,
            "input_url": profile.input_url,
            "name": profile.name,
            "category": profile.category,
            "country_code": profile.country_code,
            "platform": profile.platform,
            "platform_confidence": profile.platform_confidence,
        }
        store_payload = {
            key: value for key, value in store_payload.items() if value is not None
        }
        store_response = await self._execute(
            lambda: (
                self._client.table("stores")
                .upsert(store_payload, on_conflict="domain")
                .select("id")
                .single()
                .execute()
            )
        )
        store_id = self._row_id(store_response, "stores")

        run_response = await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .upsert(
                    {
                        "job_id": job_id,
                        "store_id": store_id,
                        "schema_version": SCHEMA_VERSION,
                    },
                    on_conflict="job_id",
                )
                .select("id")
                .single()
                .execute()
            )
        )
        crawl_id = self._row_id(run_response, "crawl_runs")

        try:
            await self._upsert_profile(crawl_id, profile)
            await self._upsert_evidence(crawl_id, profile.evidence)
            await self._upsert_technologies(crawl_id, profile)
            await self._upsert_social_links(crawl_id, profile)
            await self._upsert_fit_score(crawl_id, profile)
            await self._upsert_cache_entry(domain, crawl_id)
            await self._execute(
                lambda: (
                    self._client.table("crawl_runs")
                    .update(
                        {
                            "status": "success",
                            "stage": "complete",
                            "progress": 100,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                            "completed_at": datetime.now(timezone.utc).isoformat(),
                            "error_code": None,
                            "error_message": None,
                        }
                    )
                    .eq("id", crawl_id)
                    .execute()
                )
            )
        except RepositoryError as error:
            await self._mark_run_failed(crawl_id, error.code)
            raise

        return StoreProfile.model_validate(
            profile.model_dump(mode="json") | {"store_id": store_id, "domain": domain}
        )

    async def _upsert_profile(self, crawl_id: int, profile: StoreProfile) -> None:
        await self._execute(
            lambda: (
                self._client.table("store_profiles")
                .upsert(
                    {
                        "crawl_id": crawl_id,
                        "product_count_estimate": profile.product_count_estimate,
                        "price_min": profile.price_min,
                        "price_max": profile.price_max,
                        "price_currency": profile.price_currency,
                        "has_email_popup": profile.has_email_popup,
                        "has_sms_optin": profile.has_sms_optin,
                        "has_discount_offer": profile.has_discount_offer,
                        "discount_text_sample": profile.discount_text_sample,
                        "contact_email": profile.contact_email,
                        "contact_name": profile.contact_name,
                        "contact_phone": profile.contact_phone,
                        "marketing_gap_note": profile.marketing_gap_note,
                        "source_pages": profile.source_pages,
                    },
                    on_conflict="crawl_id",
                )
                .execute()
            )
        )

    async def _upsert_evidence(
        self,
        crawl_id: int,
        records: Sequence[EvidenceRecord],
    ) -> None:
        if not records:
            return
        payload = []
        for record in records:
            item = record.model_dump(mode="json")
            evidence_key = hashlib.sha256(
                json.dumps(item, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            evidence_payload = {
                key: value for key, value in item.items() if value is not None
            }
            payload.append(
                {"crawl_id": crawl_id, "evidence_key": evidence_key, **evidence_payload}
            )
        await self._execute(
            lambda: (
                self._client.table("field_evidence")
                .upsert(payload, on_conflict="crawl_id,evidence_key")
                .execute()
            )
        )

    async def _upsert_technologies(self, crawl_id: int, profile: StoreProfile) -> None:
        if not profile.detected_technologies:
            return
        payload = [
            {"crawl_id": crawl_id, **technology.model_dump(mode="json")}
            for technology in profile.detected_technologies
        ]
        await self._execute(
            lambda: (
                self._client.table("detected_technologies")
                .upsert(
                    payload,
                    on_conflict="crawl_id,category,name,source_url",
                )
                .execute()
            )
        )

    async def _upsert_social_links(self, crawl_id: int, profile: StoreProfile) -> None:
        if not profile.social_links:
            return
        payload = [
            {"crawl_id": crawl_id, **link.model_dump(mode="json")}
            for link in profile.social_links
        ]
        await self._execute(
            lambda: (
                self._client.table("social_links")
                .upsert(payload, on_conflict="crawl_id,platform,url")
                .execute()
            )
        )

    async def _upsert_fit_score(self, crawl_id: int, profile: StoreProfile) -> None:
        if profile.fit_score is None:
            return
        payload = {
            "crawl_id": crawl_id,
            **profile.fit_score.model_dump(mode="json"),
        }
        await self._execute(
            lambda: (
                self._client.table("fit_scores")
                .upsert(payload, on_conflict="crawl_id")
                .execute()
            )
        )

    async def _upsert_cache_entry(self, domain: str, crawl_id: int) -> None:
        created_at = datetime.now(timezone.utc)
        await self._execute(
            lambda: (
                self._client.table("cache_entries")
                .upsert(
                    {
                        "cache_key": self._cache_key(domain),
                        "crawl_id": crawl_id,
                        "schema_version": SCHEMA_VERSION,
                        "created_at": created_at.isoformat(),
                        "expires_at": (created_at + CACHE_TTL).isoformat(),
                    },
                    on_conflict="cache_key",
                )
                .execute()
            )
        )

    @classmethod
    def _cache_key(cls, domain: str) -> str:
        canonical_domain = cls._canonical_domain(domain)
        rules_path = (
            Path(__file__).parents[1]
            / "analysis"
            / "config"
            / "scoring_rules.json"
        )
        try:
            scoring_rules_digest = hashlib.sha256(rules_path.read_bytes()).hexdigest()
        except OSError:
            scoring_rules_digest = "unavailable"
        versioned_key = (
            f"{canonical_domain}|{SCHEMA_VERSION}|{CACHE_RULE_VERSION}|"
            f"{scoring_rules_digest}"
        )
        return hashlib.sha256(versioned_key.encode("utf-8")).hexdigest()

    async def _mark_run_failed(self, crawl_id: int, error_code: str) -> None:
        await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .update(
                    {
                        "status": "failed",
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                        "error_code": error_code,
                        "error_message": "The research result could not be saved.",
                    }
                )
                .eq("id", crawl_id)
                .execute()
            )
        )

    async def _execute(self, operation: Callable[[], T]) -> T:
        for attempt in range(RETRY_ATTEMPTS):
            try:
                return await asyncio.to_thread(operation)
            except APIError as error:
                error_code = getattr(error, "code", None) or "postgrest_error"
                logger.warning("Supabase query failed with code=%s", error_code)
                raise RepositoryError(
                    "database_error",
                    "The research result could not be saved.",
                ) from error
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                if attempt < RETRY_ATTEMPTS - 1:
                    await asyncio.sleep(0.05 * (attempt + 1))
                    continue
                logger.warning("Supabase connection failed after bounded retries.")
                raise RepositoryError(
                    "database_unavailable",
                    "The database is temporarily unavailable.",
                    status="unavailable",
                ) from error
        raise RuntimeError("Supabase retry loop ended unexpectedly.")

    @staticmethod
    def _row_id(response: object, table: str) -> int:
        data = getattr(response, "data", None)
        if not isinstance(data, dict):
            raise RepositoryError(
                "invalid_database_response",
                f"The database returned an invalid {table} response.",
            )
        row_id = data.get("id")
        if not isinstance(row_id, int):
            raise RepositoryError(
                "invalid_database_response",
                f"The database returned an invalid {table} identifier.",
            )
        return row_id

    @classmethod
    def _profile_from_job_row(cls, row: dict[str, object]) -> StoreProfile:
        store = cls._related_one(row.get("stores"))
        profile = cls._related_one(row.get("store_profiles"))
        if store is None or profile is None:
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an incomplete successful job.",
            )
        evidence = cls._related_many(row.get("field_evidence"))
        technologies = cls._related_many(row.get("detected_technologies"))
        social_links = cls._related_many(row.get("social_links"))
        fit_score = cls._related_one(row.get("fit_scores"))

        payload = {
            "store_id": store.get("id"),
            "domain": store.get("domain"),
            "input_url": store.get("input_url"),
            "name": store.get("name"),
            "category": store.get("category"),
            "country_code": store.get("country_code"),
            "platform": store.get("platform", "unknown"),
            "platform_confidence": store.get("platform_confidence", "low"),
            **profile,
            "evidence": evidence,
            "detected_technologies": technologies,
            "social_links": social_links,
            "fit_score": fit_score,
        }
        try:
            return StoreProfile.model_validate(payload)
        except (TypeError, ValueError) as error:
            raise RepositoryError(
                "invalid_database_response",
                "The database returned an invalid research profile.",
            ) from error

    @staticmethod
    def _related_one(value: object) -> dict[str, object] | None:
        if isinstance(value, dict):
            return value
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value[0]
        return None

    @staticmethod
    def _related_many(value: object) -> list[dict[str, object]]:
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            return [value]
        return []

    @staticmethod
    def _canonical_domain(domain: str) -> str:
        normalized = domain.strip().lower().rstrip(".")
        if not normalized or "/" in normalized or "@" in normalized:
            raise RepositoryError(
                "invalid_store_domain",
                "The store profile has an invalid canonical domain.",
            )
        try:
            return normalized.encode("idna").decode("ascii")
        except UnicodeError as error:
            raise RepositoryError(
                "invalid_store_domain",
                "The store profile has an invalid canonical domain.",
            ) from error
