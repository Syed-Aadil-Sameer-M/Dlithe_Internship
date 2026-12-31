import asyncio
import ipaddress
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from app.analysis.evidence_validator import ValidationResult, to_confidence_bucket
from app.analysis.narrative_service import generate_marketing_note
from app.analysis.scoring import score_evidence
from app.models.api import EvidenceRecord, ResearchRequest, StoreProfile
from app.repositories.supabase_repository import SupabaseRepository
from app.services.job_manager import ResearchJobManager
from app.services.orchestrator import (
    PipelineDependencies,
    ResearchOrchestrator,
    StageError,
)
from app.services.url_guard import URLGuard, ValidatedURL


@dataclass(frozen=True)
class ExtractionWork:
    target: ValidatedURL
    bundle: Any
    extraction: Any
    pages_scanned: int


@dataclass(frozen=True)
class ValidatedExtraction:
    target: ValidatedURL
    bundle: Any
    extraction: Any
    evidence: ValidationResult
    pages_scanned: int


Crawler = Callable[[ValidatedURL], Awaitable[Any]]
Extractor = Callable[[Any], Any]


def _value(record: Any, *names: str) -> Any:
    for name in names:
        if isinstance(record, dict) and name in record:
            return record[name]
        if hasattr(record, name):
            return getattr(record, name)
    return None


def _status(value: Any) -> str:
    return str(getattr(value, "value", value) or "").strip().lower()


def _host_resolver_rule(target: ValidatedURL) -> str:
    address = ipaddress.ip_address(target.resolved_addresses[0])
    pinned_address = f"[{address}]" if address.version == 6 else str(address)
    return (
        f"--host-resolver-rules=MAP {target.hostname} {pinned_address},"
        "MAP * ~NOTFOUND"
    )


def _profile_from_extraction(
    target: ValidatedURL,
    bundle: Any,
    extraction: Any,
    evidence: list[EvidenceRecord],
) -> StoreProfile:
    raw = extraction.to_dict()
    platform = str(raw.get("platform") or "").strip().lower()
    platform = (
        platform
        if platform in {"shopify", "woocommerce", "magento"}
        else "other" if platform and platform not in {"unknown", "not observed"}
        else "unknown"
    )
    platform_confidence = to_confidence_bucket(raw.get("platform_confidence")) or "low"
    records = list(_value(bundle, "records") or [])
    source_pages = list(
        dict.fromkeys(
            str(_value(record, "canonical_url") or _value(record, "source_url"))
            for record in records
            if _status(_value(record, "access_state")) == "accessible"
            and (_value(record, "canonical_url") or _value(record, "source_url"))
        )
    )

    technologies = [
        item.to_dict() if hasattr(item, "to_dict") else item
        for item in (_value(extraction, "detected_technologies") or [])
    ]
    social_links = [
        item.to_dict() if hasattr(item, "to_dict") else item
        for item in (_value(extraction, "social_links") or [])
    ]

    country_code = raw.get("country_code")
    if not isinstance(country_code, str) or len(country_code.strip()) != 2:
        country_code = None

    return StoreProfile(
        domain=target.hostname,
        input_url=target.normalized_url,
        name=raw.get("store_name"),
        category=raw.get("category"),
        country_code=country_code.upper() if country_code else None,
        platform=platform,
        platform_confidence=platform_confidence,
        product_count_estimate=raw.get("product_count_estimate"),
        price_min=raw.get("price_min"),
        price_max=raw.get("price_max"),
        price_currency=raw.get("price_currency"),
        has_email_popup=raw.get("has_email_popup", "not_observed"),
        has_sms_optin=raw.get("has_sms_optin", "not_observed"),
        has_discount_offer=raw.get("has_discount_offer", "not_observed"),
        discount_text_sample=raw.get("discount_text_sample"),
        contact_email=raw.get("contact_email"),
        contact_name=raw.get("contact_name"),
        contact_phone=raw.get("contact_phone"),
        source_pages=source_pages,
        evidence=evidence,
        detected_technologies=technologies,
        social_links=social_links,
    )


def build_research_job_manager(
    repository: SupabaseRepository,
    *,
    url_guard: URLGuard | None = None,
    crawler: Crawler | None = None,
    extractor: Extractor | None = None,
) -> ResearchJobManager:
    guard = url_guard or URLGuard()

    async def validate(request: ResearchRequest) -> ValidatedURL:
        return await guard.validate(request.store_url)

    async def crawl(target: ValidatedURL) -> Any:
        if crawler is not None:
            return await crawler(target)

        from browser_automation import CrawlPolicy, SafeCrawler
        from browser_automation.config import (
            BrowserContextConfig,
            BrowserLaunchConfig,
        )
        from browser_automation.factory import BrowserFactory
        from browser_automation.guard import FailClosedUrlGuard

        policy = CrawlPolicy()
        factory = BrowserFactory(
            launch_config=BrowserLaunchConfig(
                args=(_host_resolver_rule(target), "--disable-features=AsyncDns")
            ),
            context_config=BrowserContextConfig(
                user_agent=policy.user_agent,
                navigation_timeout_ms=int(policy.page_timeout_seconds * 1000),
            ),
        )
        crawler_instance = SafeCrawler(
            policy=policy,
            url_guard=FailClosedUrlGuard(allowed_hosts={target.hostname}),
            factory=factory,
        )
        return await crawler_instance.crawl_site(target.normalized_url)

    async def extract(bundle: Any) -> ExtractionWork:
        target_url = str(_value(bundle, "base_url") or "")
        try:
            target = await guard.validate(target_url)
        except ValueError as error:
            raise StageError(
                "crawl_result_url_invalid",
                "The crawler returned an invalid store URL.",
            ) from error

        records = list(_value(bundle, "records") or [])
        accessible = [
            record
            for record in records
            if _status(_value(record, "access_state")) == "accessible"
        ]
        if not accessible:
            states = {_status(_value(record, "access_state")) for record in records}
            if states and states == {"blocked"}:
                raise StageError(
                    "crawl_blocked",
                    "The store pages could not be accessed.",
                    status="blocked",
                )
            raise StageError(
                "crawl_unavailable",
                "No store pages were available for research.",
                status="unavailable",
            )

        if extractor is None:
            from scraper_detection import extract_store_data

            extraction = await asyncio.to_thread(extract_store_data, bundle)
        else:
            extraction = await asyncio.to_thread(extractor, bundle)
        return ExtractionWork(
            target=target,
            bundle=bundle,
            extraction=extraction,
            pages_scanned=len(accessible),
        )

    async def validate_evidence(work: ExtractionWork) -> ValidatedExtraction:
        from app.analysis.evidence_validator import validate_evidence

        validation = await validate_evidence(
            _value(work.extraction, "evidence_records") or []
        )
        return ValidatedExtraction(
            target=work.target,
            bundle=work.bundle,
            extraction=work.extraction,
            evidence=validation,
            pages_scanned=work.pages_scanned,
        )

    async def analyze(work: ValidatedExtraction) -> StoreProfile:
        profile = _profile_from_extraction(
            work.target,
            work.bundle,
            work.extraction,
            work.evidence.records,
        )
        result = score_evidence(work.evidence, pages_scanned=work.pages_scanned)
        profile.fit_score = result.to_fit_score_summary()
        profile.marketing_gap_note = await generate_marketing_note(
            profile.evidence, score=result.to_narrative_score()
        )
        return profile

    async def persist(job_id: str, profile: StoreProfile) -> StoreProfile:
        return await repository.persist_profile(job_id, profile)

    async def get_cached_profile(target: ValidatedURL) -> StoreProfile | None:
        return await repository.get_fresh_cached_profile(target.hostname)

    dependencies = PipelineDependencies(
        validate_url=validate,
        crawl=crawl,
        extract=extract,
        validate_evidence=validate_evidence,
        score_and_narrative=analyze,
        persist=persist,
        get_cached_profile=get_cached_profile,
    )
    return ResearchJobManager(
        guard,
        repository,
        ResearchOrchestrator(dependencies),
    )
