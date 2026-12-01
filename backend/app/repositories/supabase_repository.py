import asyncio
import hashlib
import json
import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Literal, TypeVar

import httpx
from postgrest.exceptions import APIError

from app.models.api import EvidenceRecord, StoreProfile
from app.repositories.protocols import SupabaseClientProtocol

logger = logging.getLogger(__name__)

T = TypeVar("T")
RETRY_ATTEMPTS = 3
CACHE_TTL = timedelta(hours=24)
SCHEMA_VERSION = "v1.0"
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

        now = datetime.now(timezone.utc).isoformat()
        run_response = await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .upsert(
                    {
                        "job_id": job_id,
                        "store_id": store_id,
                        "status": "running",
                        "schema_version": SCHEMA_VERSION,
                        "started_at": now,
                        "completed_at": None,
                        "error_message": None,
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
                            "completed_at": datetime.now(timezone.utc).isoformat(),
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
                        "cache_key": domain,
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

    async def _mark_run_failed(self, crawl_id: int, error_code: str) -> None:
        await self._execute(
            lambda: (
                self._client.table("crawl_runs")
                .update(
                    {
                        "status": "failed",
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                        "error_message": error_code,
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
