"""D3 Pipeline Facade (Developer 3 - Scraping & Detection).

Orchestrates deterministic extraction and technology detection across crawled pages:
- JSON-LD product extraction
- DOM product extraction (fallback)
- Store profile details (name, about text)
- Business contact & social links
- E-commerce platform fingerprint rules (Shopify, WooCommerce, Magento)

Consumes D2 CrawlBundle / CrawlRecord objects without importing Playwright or
browser automation internals. Emits canonical EvidenceRecord collections for
downstream D4 validation/scoring and D1 persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup

from scraper_detection._html_utils import (
    PageDOMIndex,
    build_page_dom_index,
    get_record_field,
    get_record_url,
)
from scraper_detection.detection.marketing_detector import (
    MarketingDetectionResult,
    MarketingDetector,
)
from scraper_detection.detection.normalization import (
    NormalizedTechnologyProfile,
    RawTechnologyCandidate,
    TechnologyObservation,
    build_normalized_technology_profile,
)
from scraper_detection.detection.platform_detector import (
    PlatformDetectionResult,
    PlatformDetector,
)
from scraper_detection.detection.review_detector import (
    ReviewAppDetector,
    ReviewDetectionResult,
)
from scraper_detection.detection.sms_detector import (
    SMSDetectionResult,
    SMSDetector,
)
from scraper_detection.extraction.contact_social_extractor import (
    ContactSocialExtractor,
    ExtractedContactSocial,
)
from scraper_detection.extraction.dom_product_extractor import (
    DOMProductExtractor,
)
from scraper_detection.extraction.observation_extractor import (
    ExtractedObservations,
    ObservationExtractor,
    ObservationScope,
)
from scraper_detection.extraction.product_extractor import (
    ExtractedProduct,
    JSONLDProductExtractor,
)
from scraper_detection.extraction.statistics_extractor import (
    ProductStatistics,
    ProductStatisticsExtractor,
)
from scraper_detection.extraction.store_extractor import (
    ExtractedStoreDetails,
    StoreExtractor,
)
from scraper_detection.schemas.evidence import (
    DetectedTechnologyRecord,
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    SocialLinkRecord,
    map_access_state,
    parse_http_url,
    status_to_db_value,
)


_PRODUCT_OFFER_FIELDS: tuple[str, ...] = (
    "product.price",
    "product.currency",
    "product.original_price",
    "product.discount_price",
)


def _rec_has_found(rec: EvidenceRecord | None) -> bool:
    return rec is not None and rec.status == EvidenceStatus.FOUND and rec.value is not None


def _rec_has_value(rec: EvidenceRecord | None) -> bool:
    return (
        rec is not None
        and rec.status in (EvidenceStatus.FOUND, EvidenceStatus.UNVERIFIED)
        and rec.value is not None
    )


def _rec_is_missing(rec: EvidenceRecord | None) -> bool:
    return rec is None or rec.status == EvidenceStatus.NOT_OBSERVED or rec.value is None


def _normalize_product_url(raw_url: str) -> str:
    """Normalize scheme and hostname to lowercase while preserving path/query case."""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return cleaned
    if not parsed.scheme or not parsed.netloc:
        return cleaned
    scheme = parsed.scheme.lower()
    try:
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        host = parsed.netloc.lower()
        port = None
    if port is not None and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        netloc = f"{host}:{port}"
    else:
        netloc = host or parsed.netloc.lower()
    return urlunsplit((scheme, netloc, parsed.path, parsed.query, ""))


@dataclass
class ExtractionCoverage:
    """Day 19 coverage and quality instrumentation for a store extraction run.

    Tracks observed crawl coverage, sample sizes, field status breakdown, and
    parse errors without reducing extraction quality to one misleading percentage.
    """

    pages_seen: int = 0
    pages_accessible: int = 0
    pages_blocked: int = 0
    pages_unavailable: int = 0
    pages_error: int = 0
    pages_missing_html: int = 0
    manifest_total_discovered: int | None = None
    manifest_selected_count: int | None = None
    manifest_skipped_count: int = 0
    manifest_failed_count: int = 0
    products_sampled: int = 0
    priced_products_sampled: int = 0
    fields_found: int = 0
    fields_not_observed: int = 0
    fields_unverified: int = 0
    fields_unavailable: int = 0
    fields_blocked: int = 0
    fields_error: int = 0
    field_status_counts: dict[str, int] = field(default_factory=dict)
    field_names_found: list[str] = field(default_factory=list)
    field_names_not_observed: list[str] = field(default_factory=list)
    parse_errors: list[dict[str, Any]] = field(default_factory=list)
    parse_error_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages_seen": self.pages_seen,
            "pages_accessible": self.pages_accessible,
            "pages_blocked": self.pages_blocked,
            "pages_unavailable": self.pages_unavailable,
            "pages_error": self.pages_error,
            "pages_missing_html": self.pages_missing_html,
            "manifest_total_discovered": self.manifest_total_discovered,
            "manifest_selected_count": self.manifest_selected_count,
            "manifest_skipped_count": self.manifest_skipped_count,
            "manifest_failed_count": self.manifest_failed_count,
            "products_sampled": self.products_sampled,
            "priced_products_sampled": self.priced_products_sampled,
            "fields_found": self.fields_found,
            "fields_not_observed": self.fields_not_observed,
            "fields_unverified": self.fields_unverified,
            "fields_unavailable": self.fields_unavailable,
            "fields_blocked": self.fields_blocked,
            "fields_error": self.fields_error,
            "field_status_counts": dict(self.field_status_counts),
            "field_names_found": list(self.field_names_found),
            "field_names_not_observed": list(self.field_names_not_observed),
            "parse_errors": list(self.parse_errors),
            "parse_error_count": self.parse_error_count,
        }


@dataclass
class StoreExtractionResult:
    """Consolidated extraction and detection results for a store crawl.

    Provides both granular typed results (platform, store, contact_social, products)
    and a unified list of canonical EvidenceRecord objects for D4/D1 consumption.
    """

    base_url: str
    records_analyzed: int
    platform: PlatformDetectionResult
    store: ExtractedStoreDetails
    contact_social: ExtractedContactSocial
    products: list[ExtractedProduct]
    marketing: MarketingDetectionResult | None = None
    sms: SMSDetectionResult | None = None
    reviews: ReviewDetectionResult | None = None
    observations: ExtractedObservations | None = None
    statistics: ProductStatistics | None = None
    coverage: ExtractionCoverage | None = None
    evidence_records: list[EvidenceRecord] = field(default_factory=list)
    detected_technologies: list[DetectedTechnologyRecord] = field(default_factory=list)
    social_links: list[SocialLinkRecord] = field(default_factory=list)
    technology_profile: NormalizedTechnologyProfile | None = None

    def get_evidence(self, field_name: str) -> EvidenceRecord | None:
        """Retrieve the primary EvidenceRecord for a specific field name."""
        for rec in self.evidence_records:
            if rec.field == field_name:
                return rec
        return None

    def get_evidence_list(self, field_prefix: str) -> list[EvidenceRecord]:
        """Retrieve all EvidenceRecords matching a prefix."""
        return [r for r in self.evidence_records if r.field.startswith(field_prefix)]

    def to_dict(self) -> dict[str, Any]:
        """Serialize extraction results to a JSON-safe, DB-schema-aligned dictionary."""
        return {
            "base_url": self.base_url,
            "records_analyzed": self.records_analyzed,
            "platform": self.platform.platform,
            "platform_confidence": (
                self.platform.evidence.confidence if self.platform.evidence else 0.0
            ),
            "store_name": (
                self.store.records["store.name"].value
                if "store.name" in self.store.records
                else None
            ),
            "store_about_text": (
                self.store.records["store.about_text"].value
                if "store.about_text" in self.store.records
                else None
            ),
            "country_code": (
                self.store.records["country_code"].value
                if "country_code" in self.store.records
                else None
            ),
            "category": (
                self.store.records["category"].value
                if "category" in self.store.records
                else None
            ),
            "contact_email": (
                self.contact_social.records["contact_email"].value
                if "contact_email" in self.contact_social.records
                else None
            ),
            "contact_name": (
                self.contact_social.records["contact_name"].value
                if "contact_name" in self.contact_social.records
                else None
            ),
            "contact_phone": (
                self.contact_social.records["contact_phone"].value
                if "contact_phone" in self.contact_social.records
                else None
            ),
            "has_email_popup": (
                status_to_db_value(self.observations.records["has_email_popup"].status)
                if self.observations and "has_email_popup" in self.observations.records
                else "not_observed"
            ),
            "has_sms_optin": (
                status_to_db_value(self.observations.records["has_sms_optin"].status)
                if self.observations and "has_sms_optin" in self.observations.records
                else "not_observed"
            ),
            "has_discount_offer": (
                status_to_db_value(self.observations.records["has_discount_offer"].status)
                if self.observations and "has_discount_offer" in self.observations.records
                else "not_observed"
            ),
            "discount_text_sample": (
                self.observations.discount_text_sample
                if self.observations
                else None
            ),
            "product_count_estimate": (
                self.statistics.authoritative_product_count if self.statistics else None
            ),
            "product_sample_size": (
                self.statistics.sample_size if self.statistics else len(self.products)
            ),
            "priced_sample_size": (
                self.statistics.priced_sample_size if self.statistics else 0
            ),
            "product_count_type": (
                self.statistics.count_type if self.statistics else "sampled"
            ),
            "authoritative_product_count": (
                self.statistics.authoritative_product_count if self.statistics else None
            ),
            "price_min": (
                self.statistics.price_min if self.statistics else None
            ),
            "price_max": (
                self.statistics.price_max if self.statistics else None
            ),
            "price_currency": (
                self.statistics.price_currency if self.statistics else None
            ),
            "product_extraction_method": (
                self.statistics.extraction_method if self.statistics else None
            ),
            "detected_technologies": [
                t.to_dict() for t in self.detected_technologies
            ],
            "technology_profile": (
                self.technology_profile.to_dict()
                if self.technology_profile is not None
                else None
            ),
            "social_links": [
                s.to_dict() for s in self.social_links
            ],
            "observation_scope": (
                self.observations.scope.to_dict()
                if self.observations is not None and self.observations.scope is not None
                else None
            ),
            "coverage": (
                self.coverage.to_dict()
                if self.coverage is not None
                else None
            ),
            "total_evidence_records": len(self.evidence_records),
        }


class D3ExtractionPipeline:
    """Orchestrates all Developer 3 extractors over crawled page records."""

    def __init__(self) -> None:
        self.platform_detector = PlatformDetector()
        self.marketing_detector = MarketingDetector()
        self.sms_detector = SMSDetector()
        self.review_detector = ReviewAppDetector()
        self.observation_extractor = ObservationExtractor()
        self.store_extractor = StoreExtractor()
        self.contact_social_extractor = ContactSocialExtractor()
        self.json_ld_extractor = JSONLDProductExtractor()
        self.dom_product_extractor = DOMProductExtractor()
        self.statistics_extractor = ProductStatisticsExtractor()

    def process_bundle(self, crawl_bundle: Any) -> StoreExtractionResult:
        """Process a D2 CrawlBundle or record collection and return StoreExtractionResult.

        Accepts:
            - A D2 CrawlBundle object (with .base_url and .records)
            - A dict representing a CrawlBundle
            - A sequence of CrawlRecord objects
        """
        # 1. Unpack records, manifest, and base_url
        records: list[Any] = []
        base_url = ""
        manifest: Any = None

        if hasattr(crawl_bundle, "records") and hasattr(crawl_bundle, "base_url"):
            records = list(crawl_bundle.records or [])
            base_url = str(crawl_bundle.base_url or "")
            manifest = getattr(crawl_bundle, "manifest", None)
        elif isinstance(crawl_bundle, dict):
            records = list(crawl_bundle.get("records", []))
            base_url = str(crawl_bundle.get("base_url", ""))
            manifest = crawl_bundle.get("manifest")
        elif isinstance(crawl_bundle, (list, tuple)):
            records = list(crawl_bundle)
            for rec in records:
                cand_url = get_record_url(rec)
                if cand_url:
                    base_url = cand_url
                    break

        # 1b. Parse rendered HTML and build a single-pass DOM index once per accessible record
        #     so downstream detectors/extractors reuse read-only trees, JSON-LD blocks, and element buckets.
        soups_by_record: dict[int, BeautifulSoup] = {}
        dom_indices_by_record: dict[int, PageDOMIndex] = {}
        json_ld_blocks_by_record: dict[int, list[Any]] = {}
        for rec in records:
            if map_access_state(get_record_field(rec, "access_state")) is not None:
                continue
            html = get_record_field(rec, "rendered_html", "")
            if isinstance(html, str) and html.strip():
                soup = BeautifulSoup(html, "html.parser")
                rec_id = id(rec)
                soups_by_record[rec_id] = soup
                dom_index = build_page_dom_index(soup)
                dom_indices_by_record[rec_id] = dom_index
                json_ld_blocks_by_record[rec_id] = dom_index.json_ld_blocks

        # 2. Run Platform Detection across bundle
        platform_result = self.platform_detector.detect_from_crawl_records(
            records, _soups=soups_by_record
        )

        # 3. Run Store Details Extraction across records
        store_result = self.store_extractor.extract_from_crawl_records(
            records, _soups=soups_by_record, _dom_indices=dom_indices_by_record
        )

        # 4. Run Contact & Social Extraction across records
        cs_result = self.contact_social_extractor.extract_from_crawl_records(
            records, _soups=soups_by_record, _dom_indices=dom_indices_by_record
        )

        # 5. Run Marketing Platform Detection across records
        marketing_result = self.marketing_detector.detect_from_crawl_records(
            records, _soups=soups_by_record
        )

        # 6. Run SMS Platform Detection across records
        sms_result = self.sms_detector.detect_from_crawl_records(
            records, _soups=soups_by_record
        )

        # 7. Run Review App Detection across records
        review_result = self.review_detector.detect_from_crawl_records(
            records, _soups=soups_by_record
        )

        # 8. Run Observation Signal Mapping across records with manifest coverage context
        obs_result = self.observation_extractor.extract_from_crawl_records(
            records,
            manifest=manifest,
            _soups=soups_by_record,
            _dom_indices=dom_indices_by_record,
        )

        # 9. Run Product Extraction (JSON-LD first, DOM fallback) across accessible records
        product_parse_errors: list[dict[str, Any]] = []
        all_products = self._extract_products_from_records(
            records,
            parse_errors_out=product_parse_errors,
            _soups=soups_by_record,
            _dom_indices=dom_indices_by_record,
        )

        # Collect parse and diagnostic inspection errors for Day 18 / Day 19 coverage
        parse_errors: list[dict[str, Any]] = [
            *getattr(self.store_extractor, "last_parse_errors", []),
            *product_parse_errors,
            *self._collect_diagnostic_errors(records),
        ]

        # 9b. Compute Day 11 Product Statistics (sampled vs authoritative)
        statistics_result = self.statistics_extractor.extract_statistics(
            products=all_products,
            records=records,
            manifest=manifest,
            base_url=base_url,
            parse_errors=parse_errors,
            _soups=soups_by_record,
            _json_ld_blocks_by_record=json_ld_blocks_by_record,
        )

        # 10. Assemble canonical DB-aligned EvidenceRecord collection
        evidence_records: list[EvidenceRecord] = []

        # Platform evidence (stores.platform)
        if platform_result.evidence:
            evidence_records.append(platform_result.evidence)

        # Dynamic DOM observation evidence (store_profiles: has_email_popup, has_sms_optin,
        # has_discount_offer, discount_text_sample)
        for o_rec in obs_result.records.values():
            if o_rec not in evidence_records:
                evidence_records.append(o_rec)

        # Store details evidence (store.name, store.about_text, country_code, category)
        for rec in store_result.records.values():
            evidence_records.append(rec)

        # Contact evidence (store_profiles: contact_email, contact_name, contact_phone)
        for rec in cs_result.records.values():
            evidence_records.append(rec)

        # Product statistics evidence (store_profiles: product_count_estimate, price_min,
        # price_max, price_currency). Individual product.* records remain internal on all_products.
        for stat_rec in statistics_result.records.values():
            evidence_records.append(stat_rec)

        # Ensure every produced evidence record has a non-empty valid source_url when base_url is valid
        parsed_base = parse_http_url(base_url)
        fallback_url = parsed_base[0] if parsed_base is not None else ""
        if fallback_url:
            for ev in evidence_records:
                if not ev.source_url:
                    ev.source_url = fallback_url

        # 11. Assemble DB-compatible detected_technologies records
        raw_technologies: list[DetectedTechnologyRecord] = [
            *platform_result.detected_technologies,
            *marketing_result.detected_technologies,
            *sms_result.detected_technologies,
            *review_result.detected_technologies,
        ]
        detected_technologies: list[DetectedTechnologyRecord] = []
        seen_techs: set[tuple[str, str]] = set()
        for tech in raw_technologies:
            key = (tech.category, tech.name)
            if key in seen_techs:
                continue
            seen_techs.add(key)
            if not tech.source_url and fallback_url:
                tech = DetectedTechnologyRecord(
                    category=tech.category,
                    name=tech.name,
                    confidence=tech.confidence,
                    evidence=tech.evidence,
                    source_url=fallback_url,
                )
            detected_technologies.append(tech)

        # 12b. Build normalized technology profile with full multi-page provenance
        technology_profile = self._build_technology_profile(
            platform_result=platform_result,
            marketing_result=marketing_result,
            sms_result=sms_result,
            review_result=review_result,
            base_url=fallback_url,
        )

        # 12. Assemble DB-compatible social_links records
        social_links: list[SocialLinkRecord] = []
        for s_link in cs_result.social_links:
            if not s_link.source_url and fallback_url:
                s_link = SocialLinkRecord(
                    platform=s_link.platform,
                    url=s_link.url,
                    follower_count=s_link.follower_count,
                    source_url=fallback_url,
                )
            social_links.append(s_link)

        coverage = self._build_extraction_coverage(
            records=records,
            manifest=manifest,
            all_products=all_products,
            statistics_result=statistics_result,
            evidence_records=evidence_records,
            parse_errors=parse_errors,
        )

        return StoreExtractionResult(
            base_url=base_url,
            records_analyzed=len(records),
            platform=platform_result,
            store=store_result,
            contact_social=cs_result,
            products=all_products,
            marketing=marketing_result,
            sms=sms_result,
            reviews=review_result,
            observations=obs_result,
            statistics=statistics_result,
            coverage=coverage,
            evidence_records=evidence_records,
            detected_technologies=detected_technologies,
            social_links=social_links,
            technology_profile=technology_profile,
        )

    def _collect_diagnostic_errors(self, records: Sequence[Any]) -> list[dict[str, Any]]:
        """Collect D2 crawl/inspection errors reported inside observation_metadata.extra_signals."""
        collected: list[dict[str, Any]] = []
        for rec in records:
            obs_meta = getattr(rec, "observation_metadata", None)
            if obs_meta is None and isinstance(rec, dict):
                obs_meta = rec.get("observation_metadata")
            if obs_meta is None:
                continue
            extra = getattr(obs_meta, "extra_signals", None)
            if extra is None and isinstance(obs_meta, dict):
                extra = obs_meta.get("extra_signals")
            if not isinstance(extra, dict):
                continue
            src = getattr(rec, "source_url", "") or getattr(rec, "canonical_url", "")
            if not src and isinstance(rec, dict):
                src = rec.get("source_url") or rec.get("canonical_url", "")
            for err_key in ("inspection_error", "crawl_error", "deadline_timeout"):
                val = extra.get(err_key)
                if val:
                    collected.append(
                        {"stage": err_key, "source_url": str(src or ""), "error": str(val)}
                    )
        return collected

    def _build_extraction_coverage(
        self,
        records: Sequence[Any],
        manifest: Any,
        all_products: Sequence[ExtractedProduct],
        statistics_result: ProductStatistics,
        evidence_records: Sequence[EvidenceRecord],
        parse_errors: Sequence[dict[str, Any]],
    ) -> ExtractionCoverage:
        """Assemble Day 19 coverage and quality instrumentation without single-percentage collapse."""
        pages_accessible = 0
        pages_blocked = 0
        pages_unavailable = 0
        pages_error = 0
        pages_missing_html = 0

        for rec in records:
            acc = getattr(rec, "access_state", None)
            if acc is None and isinstance(rec, dict):
                acc = rec.get("access_state")
            inacc = map_access_state(acc)
            if inacc is None:
                pages_accessible += 1
                r_html = getattr(rec, "rendered_html", "") or (
                    rec.get("rendered_html", "") if isinstance(rec, dict) else ""
                )
                r_txt = getattr(rec, "visible_text", "") or (
                    rec.get("visible_text", "") if isinstance(rec, dict) else ""
                )
                if (not isinstance(r_html, str) or not r_html.strip()) and (
                    not isinstance(r_txt, str) or not r_txt.strip()
                ):
                    pages_missing_html += 1
            elif inacc == EvidenceStatus.BLOCKED:
                pages_blocked += 1
            elif inacc == EvidenceStatus.UNAVAILABLE:
                pages_unavailable += 1
            elif inacc == EvidenceStatus.ERROR:
                pages_error += 1

        manifest_total: int | None = None
        manifest_selected: int | None = None
        manifest_skipped = 0
        manifest_failed = 0
        if manifest is not None:
            td = getattr(manifest, "total_discovered", None)
            if td is None and isinstance(manifest, dict):
                td = manifest.get("total_discovered")
            if isinstance(td, int):
                manifest_total = td
            sel = getattr(manifest, "selected_urls", None)
            if sel is None and isinstance(manifest, dict):
                sel = manifest.get("selected_urls")
            if isinstance(sel, (list, tuple)):
                manifest_selected = len(sel)
            sk = getattr(manifest, "skipped_urls", None)
            if sk is None and isinstance(manifest, dict):
                sk = manifest.get("skipped_urls")
            if isinstance(sk, (list, tuple)):
                manifest_skipped = len(sk)
            fl = getattr(manifest, "failed_urls", None)
            if fl is None and isinstance(manifest, dict):
                fl = manifest.get("failed_urls")
            if isinstance(fl, (list, tuple)):
                manifest_failed = len(fl)

        status_counts: dict[str, int] = {
            "found": 0,
            "not_observed": 0,
            "unverified": 0,
            "unavailable": 0,
            "blocked": 0,
            "error": 0,
        }
        names_found: list[str] = []
        names_not_observed: list[str] = []
        for ev in evidence_records:
            db_st = status_to_db_value(ev.status)
            status_counts[db_st] = status_counts.get(db_st, 0) + 1
            if ev.status == EvidenceStatus.FOUND:
                names_found.append(ev.field)
            elif ev.status == EvidenceStatus.NOT_OBSERVED:
                names_not_observed.append(ev.field)

        return ExtractionCoverage(
            pages_seen=len(records),
            pages_accessible=pages_accessible,
            pages_blocked=pages_blocked,
            pages_unavailable=pages_unavailable,
            pages_error=pages_error,
            pages_missing_html=pages_missing_html,
            manifest_total_discovered=manifest_total,
            manifest_selected_count=manifest_selected,
            manifest_skipped_count=manifest_skipped,
            manifest_failed_count=manifest_failed,
            products_sampled=len(all_products),
            priced_products_sampled=statistics_result.priced_sample_size,
            fields_found=status_counts["found"],
            fields_not_observed=status_counts["not_observed"],
            fields_unverified=status_counts["unverified"],
            fields_unavailable=status_counts["unavailable"],
            fields_blocked=status_counts["blocked"],
            fields_error=status_counts["error"],
            field_status_counts=status_counts,
            field_names_found=names_found,
            field_names_not_observed=names_not_observed,
            parse_errors=list(parse_errors),
            parse_error_count=len(parse_errors),
        )

    def _build_technology_profile(
        self,
        platform_result: PlatformDetectionResult,
        marketing_result: MarketingDetectionResult,
        sms_result: SMSDetectionResult,
        review_result: ReviewDetectionResult,
        base_url: str,
    ) -> NormalizedTechnologyProfile:
        """Assemble NormalizedTechnologyProfile from detector outputs without altering confidences."""
        candidates: list[RawTechnologyCandidate] = []
        fallback_dt = datetime.now(timezone.utc)

        def to_observations(inds: Sequence[Any], rule_ver: str, fallback_ts: datetime) -> list[TechnologyObservation]:
            return [
                TechnologyObservation(
                    source_url=getattr(ind, "source_url", "") or base_url,
                    observed_at=getattr(ind, "observed_at", None) or fallback_ts,
                    signal_type=ind.signal_type,
                    indicator_name=ind.indicator_name,
                    method=ind.method,
                    strength=ind.strength,
                    evidence_snippet=ind.matched_value,
                    rule_version=rule_ver,
                    raw_name=ind.platform,
                )
                for ind in inds
            ]

        # Ecommerce platform candidates
        plat_inds = platform_result.raw_indicators or platform_result.matched_indicators
        plat_grouped: dict[str, list[Any]] = {}
        for ind in plat_inds:
            plat_grouped.setdefault(ind.platform, []).append(ind)
        plat_scores = (platform_result.confidence_breakdown or {}).get("platform_scores", {})
        plat_fallback_ts = platform_result.evidence.observed_at if platform_result.evidence else fallback_dt
        for plat_name, inds in plat_grouped.items():
            is_top = plat_name == platform_result.platform
            conf = (
                platform_result.evidence.confidence
                if is_top and platform_result.evidence
                else float(plat_scores.get(plat_name, {}).get("confidence", 0.0))
            )
            status = (
                platform_result.evidence.status
                if is_top and platform_result.evidence
                else EvidenceStatus.UNVERIFIED
            )
            candidates.append(
                RawTechnologyCandidate(
                    raw_name=plat_name,
                    category="ecommerce",
                    status=status,
                    confidence=conf,
                    active_usage_proved=False,
                    observations=to_observations(inds, platform_result.rule_version, plat_fallback_ts),
                    detector_version=platform_result.detector_version,
                    rule_version=platform_result.rule_version,
                )
            )

        # Marketing, SMS, and Review detector candidates
        for result, category in (
            (marketing_result, "marketing"),
            (sms_result, "sms"),
            (review_result, "review"),
        ):
            inds_all = getattr(result, "raw_indicators", None) or getattr(result, "matched_indicators", [])
            grouped: dict[str, list[Any]] = {}
            for ind in inds_all:
                grouped.setdefault(ind.platform, []).append(ind)
            res_fallback_ts = result.evidence.observed_at if result.evidence else fallback_dt
            det_ver = getattr(result, "detector_version", "1.0")
            rule_ver = getattr(result, "rule_version", "1.0")
            detected_names = set(getattr(result, "detected_platforms", []))

            for plat_name, inds in grouped.items():
                info = (result.confidence_breakdown or {}).get(plat_name, {})
                conf = float(
                    info.get(
                        "confidence",
                        result.evidence.confidence if result.evidence else 0.0,
                    )
                )
                status = (
                    EvidenceStatus.FOUND
                    if plat_name in detected_names
                    else EvidenceStatus.UNVERIFIED
                )
                active_proved = any(getattr(ind, "active_usage_proved", False) for ind in inds)
                candidates.append(
                    RawTechnologyCandidate(
                        raw_name=plat_name,
                        category=category,
                        status=status,
                        confidence=conf,
                        active_usage_proved=active_proved,
                        observations=to_observations(inds, rule_ver, res_fallback_ts),
                        detector_version=det_ver,
                        rule_version=rule_ver,
                    )
                )

        detector_versions = {
            "ecommerce": platform_result.detector_version,
            "marketing": marketing_result.detector_version,
            "sms": sms_result.detector_version,
            "review": review_result.detector_version,
        }
        rule_versions = {
            "ecommerce": platform_result.rule_version,
            "marketing": marketing_result.rule_version,
            "sms": sms_result.rule_version,
            "review": review_result.rule_version,
        }
        return build_normalized_technology_profile(
            candidates=candidates,
            fallback_source_url=base_url,
            detector_versions=detector_versions,
            rule_versions=rule_versions,
        )

    def _extract_products_from_records(
        self,
        records: Sequence[Any],
        parse_errors_out: list[dict[str, Any]] | None = None,
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _dom_indices: dict[int, PageDOMIndex] | None = None,
    ) -> list[ExtractedProduct]:
        """Extract products from accessible records, prioritizing JSON-LD over DOM."""
        combined_products: list[ExtractedProduct] = []
        seen_index: dict[tuple[str, ...], int] = {}

        for rec in records:
            # Check access state
            access_state = get_record_field(rec, "access_state")
            access_state_str = (
                access_state.value
                if isinstance(access_state, Enum)
                else str(access_state or "Accessible")
            )
            if access_state_str.strip().lower() != "accessible":
                continue

            # Route by page type: skip dedicated about/contact pages for product extraction
            page_type = get_record_field(rec, "page_type")
            page_type_str = (
                page_type.value
                if isinstance(page_type, Enum)
                else str(page_type or "")
            )
            page_type_norm = page_type_str.strip().lower()
            if page_type_norm in ("about", "contact"):
                continue

            rec_soup = _soups.get(id(rec)) if _soups is not None else None
            rec_index = _dom_indices.get(id(rec)) if _dom_indices is not None else None

            # Step A: Try JSON-LD extraction, otherwise fall back to DOM product extraction
            page_products = self.json_ld_extractor.extract_from_crawl_record(
                rec,
                _soup=rec_soup,
                _json_ld_blocks=rec_index.json_ld_blocks if rec_index is not None else None,
                _json_ld_errors=rec_index.json_ld_errors if rec_index is not None else None,
            )
            if parse_errors_out is not None:
                parse_errors_out.extend(getattr(self.json_ld_extractor, "last_parse_errors", []))

            if not page_products:
                page_products = self.dom_product_extractor.extract_from_crawl_record(
                    rec, _soup=rec_soup, _dom_index=rec_index
                )

            for p in page_products:
                key = self._product_identity_key(p)
                if key is None:
                    # Do not deduplicate URL-less products across separate CrawlRecords
                    combined_products.append(p)
                elif key in seen_index:
                    self._enrich_matched_product(
                        combined_products[seen_index[key]],
                        p,
                        incoming_page_type=page_type_norm,
                    )
                else:
                    seen_index[key] = len(combined_products)
                    combined_products.append(p)

        return combined_products

    def _enrich_matched_product(
        self,
        existing: ExtractedProduct,
        incoming: ExtractedProduct,
        *,
        incoming_page_type: str = "",
    ) -> None:
        """Enrich an existing URL-matched product record coherently without splitting offers."""
        is_detail_page = incoming_page_type in ("product", "product_detail")

        self._merge_product_offer(existing, incoming)

        for field_name, cand_rec in incoming.records.items():
            if field_name in _PRODUCT_OFFER_FIELDS:
                continue

            cur_rec = existing.records.get(field_name)
            if cur_rec is None:
                existing.records[field_name] = cand_rec
                continue

            if _rec_is_missing(cur_rec):
                if _rec_has_value(cand_rec):
                    existing.records[field_name] = cand_rec
                continue

            if (
                cur_rec.status != EvidenceStatus.FOUND
                and cand_rec.status == EvidenceStatus.FOUND
                and cand_rec.value is not None
            ):
                existing.records[field_name] = cand_rec
                continue

            if cand_rec.status != EvidenceStatus.FOUND or cand_rec.value is None:
                continue

            if field_name == "product.title":
                cur_title = str(cur_rec.value).strip()
                cand_title = str(cand_rec.value).strip()
                cur_truncated = cur_title.endswith(("...", "\u2026"))
                cand_truncated = cand_title.endswith(("...", "\u2026"))
                if cand_truncated:
                    continue
                if cur_truncated and (
                    is_detail_page
                    or cand_rec.method == EvidenceMethod.JSON_LD
                    or len(cand_title) >= len(cur_title.rstrip(".\u2026 "))
                ):
                    existing.records[field_name] = cand_rec
                elif (
                    cand_rec.method == EvidenceMethod.JSON_LD
                    and cur_rec.method != EvidenceMethod.JSON_LD
                ):
                    existing.records[field_name] = cand_rec
                continue

            if (
                cand_rec.method == EvidenceMethod.JSON_LD
                and cur_rec.method != EvidenceMethod.JSON_LD
            ):
                existing.records[field_name] = cand_rec

    def _merge_product_offer(
        self,
        existing: ExtractedProduct,
        incoming: ExtractedProduct,
    ) -> None:
        """Merge price/currency/discount offer fields atomically to keep provenance and amounts coherent."""
        cur_price = existing.records.get("product.price")
        cur_curr = existing.records.get("product.currency")
        cand_price = incoming.records.get("product.price")
        cand_curr = incoming.records.get("product.currency")

        cur_has_price = _rec_has_value(cur_price)
        cur_has_offer = cur_has_price or _rec_has_value(cur_curr)
        cand_has_price = _rec_has_found(cand_price)
        cand_has_curr = _rec_has_found(cand_curr)

        def _adopt_incoming_offer() -> None:
            for fld in _PRODUCT_OFFER_FIELDS:
                if fld in incoming.records:
                    existing.records[fld] = incoming.records[fld]

        # Ensure all offer slots exist if missing on existing
        for fld in _PRODUCT_OFFER_FIELDS:
            if fld not in existing.records and fld in incoming.records:
                existing.records[fld] = incoming.records[fld]

        if not cur_has_offer:
            if cand_has_price or _rec_has_value(cand_curr):
                _adopt_incoming_offer()
            return

        # Never adopt an incoming currency independently when incoming observed no price
        # and existing already holds a price (avoids mixing DOM price + JSON-LD currency).
        if not cand_has_price:
            if not cur_has_price and _rec_has_found(cand_curr) and not _rec_has_found(cur_curr):
                existing.records["product.currency"] = cand_curr  # type: ignore[assignment]
            return

        cur_coherent_found = _rec_has_found(cur_price) and _rec_has_found(cur_curr)
        cand_coherent_found = cand_has_price and cand_has_curr

        # Coherent incoming FOUND price+currency upgrades incomplete/UNVERIFIED offers atomically,
        # or upgrades non-JSON-LD offers to JSON-LD without leaving stale original/discount prices.
        if cand_coherent_found:
            if not cur_coherent_found:
                _adopt_incoming_offer()
                return
            if (
                cand_price is not None
                and cand_price.method == EvidenceMethod.JSON_LD
                and (cur_price is None or cur_price.method != EvidenceMethod.JSON_LD)
            ):
                _adopt_incoming_offer()
                return

            # Same-method coherent offer: only fill missing discount/original pair if price & currency match
            if (
                cur_price is not None
                and cur_curr is not None
                and cand_price is not None
                and cand_curr is not None
                and cur_price.value == cand_price.value
                and str(cur_curr.value).strip().upper() == str(cand_curr.value).strip().upper()
            ):
                cur_orig = existing.records.get("product.original_price")
                cur_disc = existing.records.get("product.discount_price")
                cand_orig = incoming.records.get("product.original_price")
                cand_disc = incoming.records.get("product.discount_price")
                if _rec_is_missing(cur_orig) and _rec_is_missing(cur_disc) and (
                    _rec_has_found(cand_orig) or _rec_has_found(cand_disc)
                ):
                    if cand_orig is not None:
                        existing.records["product.original_price"] = cand_orig
                    if cand_disc is not None:
                        existing.records["product.discount_price"] = cand_disc
            return

        # Incoming has FOUND price without FOUND currency: only adopt if existing also lacked FOUND currency
        if not _rec_has_found(cur_curr) and (
            not cur_has_price
            or (
                cand_price is not None
                and cand_price.method == EvidenceMethod.JSON_LD
                and (cur_price is None or cur_price.method != EvidenceMethod.JSON_LD)
                and _rec_is_missing(cur_curr)
            )
        ):
            _adopt_incoming_offer()

    def _product_identity_key(
        self,
        p: ExtractedProduct,
    ) -> tuple[str, ...] | None:
        """Derive cross-page identity key strictly from normalized product.url."""
        url_rec = p.records.get("product.url")
        raw_url = (
            url_rec.value.strip()
            if url_rec and isinstance(url_rec.value, str) and url_rec.value.strip()
            else None
        )
        if raw_url:
            return ("url", _normalize_product_url(raw_url))

        return None


def extract_store_data(crawl_bundle: Any) -> StoreExtractionResult:
    """Canonical D3 pipeline entry point.

    Accepts a D2 CrawlBundle, CrawlRecord list, or bundle dictionary, and
    runs the full deterministic extraction & platform detection suite.

    Returns:
        StoreExtractionResult containing typed sub-results and a flat
        list of canonical EvidenceRecord objects.
    """
    pipeline = D3ExtractionPipeline()
    return pipeline.process_bundle(crawl_bundle)
