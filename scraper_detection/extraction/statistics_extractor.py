"""Product Statistics Extractor (Developer 3 - Scraping & Detection, Day 11).

Computes sampled vs authoritative product statistics from extracted products,
crawled page metadata, and D2 CrawlBundle.manifest without guessing or inflating
sampled counts as exhaustive store catalogue totals.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Sequence
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from scraper_detection.extraction.product_extractor import ExtractedProduct
from scraper_detection.schemas.evidence import (
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    map_access_state,
    parse_iso_timestamp,
)

SUPPORTED_STATISTICS_FIELDS: tuple[str, ...] = (
    "product_count_estimate",
    "price_min",
    "price_max",
    "price_currency",
)

# Pagination and catalog-total patterns that explicitly report a total product/result count.
# Intentionally excludes mini-cart ("Total items: 2"), stock ("Only 5 items available"), and review counts.
PAGINATION_TOTAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bshowing\s+\d+\s*[-–—to]+\s*\d+\s+of\s+(\d{1,7})\s+(?:products?|items?|results?)\b",
        re.I,
    ),
    re.compile(
        r"\b\d+\s*[-–—]\s*\d+\s+of\s+(\d{1,7})\s+(?:products?|items?|results?)\b",
        re.I,
    ),
    re.compile(
        r"\b(\d{1,7})\s+(?:total\s+)?products?\s+(?:in\s+(?:our\s+|the\s+)?catalog(?:ue)?|found)\b",
        re.I,
    ),
)

COLLECTION_URL_PATH_HINTS: tuple[str, ...] = (
    "/collections/",
    "/collection/",
    "/category/",
    "/categories/",
    "/shop/",
    "/catalog/",
    "/catalogue/",
)

FREE_PRODUCT_KEYWORDS = re.compile(
    r"\b(?:free|complimentary|gift|sample|trial)\b",
    re.I,
)

# Full-catalog URL path hints (versus single narrow sub-collection)
FULL_CATALOG_PATH_HINTS: tuple[str, ...] = (
    "/collections/all",
    "/shop",
    "/catalog",
    "/catalogue",
    "/products",
    "/all-products",
)

# Featured / carousel widget names on home/product pages that do NOT represent store total
WIDGET_LIST_NAMES = re.compile(
    r"\b(?:featured|best\s*sellers?|trending|related|recommended|you\s+may\s+also\s+like|recently\s+viewed|new\s+arrivals)\b",
    re.I,
)

PRODUCT_URL_PATH_HINTS: tuple[str, ...] = (
    "/product/",
    "/products/",
    "/item/",
    "/p/",
    "/dp/",
)


@dataclass
class ProductStatistics:
    """Aggregated catalog & pricing statistics derived strictly from verifiable evidence."""

    sample_size: int
    priced_sample_size: int
    price_min: float | None
    price_max: float | None
    price_currency: str | None
    extraction_method: str | None  # "json_ld", "dom", "mixed", or None
    count_type: str  # "sampled" or "authoritative"
    authoritative_product_count: int | None = None
    records: dict[str, EvidenceRecord] = field(default_factory=dict)

    @property
    def is_authoritative(self) -> bool:
        return self.count_type == "authoritative" and self.authoritative_product_count is not None

    def get_record(self, field_name: str) -> EvidenceRecord | None:
        return self.records.get(field_name)

    def to_evidence_list(self) -> list[EvidenceRecord]:
        return list(self.records.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_size": self.sample_size,
            "priced_sample_size": self.priced_sample_size,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "price_currency": self.price_currency,
            "extraction_method": self.extraction_method,
            "count_type": self.count_type,
            "authoritative_product_count": self.authoritative_product_count,
        }


class ProductStatisticsExtractor:
    """Computes sampled vs authoritative product statistics from D3 outputs and D2 bundles."""

    def extract_statistics(
        self,
        products: Sequence[ExtractedProduct],
        records: Sequence[Any] = (),
        manifest: Any = None,
        base_url: str = "",
        parse_errors: Sequence[Any] | None = None,
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _json_ld_blocks_by_record: dict[int, Sequence[Any]] | None = None,
    ) -> ProductStatistics:
        """Compute ProductStatistics and canonical EvidenceRecords without fabricating totals."""
        now = datetime.now(timezone.utc)
        record_list = list(records or [])
        product_list = list(products or [])
        parse_error_list = list(parse_errors or [])

        # 1. Inspect access states and timestamps across CrawlRecords
        earliest_time: datetime | None = None
        first_source_url = ""
        blocked_url = ""
        unavailable_url = ""
        error_url = ""
        has_accessible = False
        has_blocked = False
        has_unavailable = False
        has_error = False

        for rec in record_list:
            rec_url = self._record_url(rec)
            if not first_source_url and rec_url:
                first_source_url = rec_url

            fetch_ts = getattr(rec, "fetch_timestamp", None)
            if fetch_ts is None and isinstance(rec, dict):
                fetch_ts = rec.get("fetch_timestamp")
            rec_dt = parse_iso_timestamp(fetch_ts)
            if rec_dt is not None and (earliest_time is None or rec_dt < earliest_time):
                earliest_time = rec_dt

            access_state = getattr(rec, "access_state", None)
            if access_state is None and isinstance(rec, dict):
                access_state = rec.get("access_state")
            inaccessible_status = map_access_state(access_state)

            if inaccessible_status is None:
                has_accessible = True
            elif inaccessible_status == EvidenceStatus.BLOCKED:
                has_blocked = True
                if not blocked_url and rec_url:
                    blocked_url = rec_url
            elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                has_unavailable = True
                if not unavailable_url and rec_url:
                    unavailable_url = rec_url
            elif inaccessible_status == EvidenceStatus.ERROR:
                has_error = True
                if not error_url and rec_url:
                    error_url = rec_url

        effective_time = earliest_time if earliest_time is not None else now
        fallback_url = first_source_url or base_url

        # If all records were inaccessible and no products exist, preserve access-state priority
        if record_list and not has_accessible and not product_list:
            if has_blocked:
                agg_status = EvidenceStatus.BLOCKED
                inacc_url = blocked_url or fallback_url
            elif has_unavailable:
                agg_status = EvidenceStatus.UNAVAILABLE
                inacc_url = unavailable_url or fallback_url
            else:
                agg_status = EvidenceStatus.ERROR
                inacc_url = error_url or fallback_url

            return ProductStatistics(
                sample_size=0,
                priced_sample_size=0,
                price_min=None,
                price_max=None,
                price_currency=None,
                extraction_method=None,
                count_type="sampled",
                authoritative_product_count=None,
                records=self._build_inaccessible_records(agg_status, inacc_url, effective_time),
            )

        # 2. Sample size and extraction method
        sample_size = len(product_list)
        extraction_method, agg_evidence_method = self._resolve_extraction_method(product_list)

        # 3. Valid prices and currency consistency check
        valid_prices: list[float] = []
        price_urls: list[str] = []
        found_currencies: list[str] = []
        unverified_currencies: list[str] = []
        priced_without_currency = 0

        for prod in product_list:
            price_rec = prod.get_record("product.price")
            curr_rec = prod.get_record("product.currency")

            has_valid_price = (
                price_rec is not None
                and price_rec.status == EvidenceStatus.FOUND
                and self._is_valid_price_for_product(price_rec.value, prod)
            )
            if has_valid_price:
                valid_prices.append(float(price_rec.value))
                if price_rec.source_url:
                    price_urls.append(price_rec.source_url)

                if curr_rec and curr_rec.status == EvidenceStatus.FOUND and isinstance(curr_rec.value, str) and curr_rec.value.strip():
                    found_currencies.append(curr_rec.value.strip().upper())
                elif curr_rec and curr_rec.status == EvidenceStatus.UNVERIFIED and curr_rec.value:
                    unverified_currencies.append(str(curr_rec.value).strip())
                else:
                    priced_without_currency += 1
            else:
                # Track currency signals on unpriced products too when resolving currency
                if curr_rec and curr_rec.status == EvidenceStatus.FOUND and isinstance(curr_rec.value, str) and curr_rec.value.strip():
                    found_currencies.append(curr_rec.value.strip().upper())
                elif curr_rec and curr_rec.status == EvidenceStatus.UNVERIFIED and curr_rec.value:
                    unverified_currencies.append(str(curr_rec.value).strip())

        priced_sample_size = len(valid_prices)
        distinct_found_currencies = set(found_currencies)
        distinct_unverified_currencies = set(unverified_currencies)

        price_min: float | None = None
        price_max: float | None = None
        price_currency: str | None = None
        currency_status = EvidenceStatus.NOT_OBSERVED
        range_status = EvidenceStatus.NOT_OBSERVED

        if len(distinct_found_currencies) > 1 or (
            len(distinct_found_currencies) == 1 and len(distinct_unverified_currencies) > 0
        ):
            # Mixed currencies: never combine different currencies into a single price range
            price_currency = None
            currency_status = EvidenceStatus.UNVERIFIED
            price_min = None
            price_max = None
            range_status = EvidenceStatus.UNVERIFIED if priced_sample_size > 0 else EvidenceStatus.NOT_OBSERVED
        elif len(distinct_unverified_currencies) > 1:
            # Multiple distinct unverified currency notations -> mixed/ambiguous
            price_currency = None
            currency_status = EvidenceStatus.UNVERIFIED
            price_min = None
            price_max = None
            range_status = EvidenceStatus.UNVERIFIED if priced_sample_size > 0 else EvidenceStatus.NOT_OBSERVED
        elif len(distinct_unverified_currencies) == 1 and len(distinct_found_currencies) == 0:
            # Ambiguous currency symbol (e.g. 'kr', 'fr') -> do not present comparable range
            price_currency = None
            currency_status = EvidenceStatus.UNVERIFIED
            price_min = None
            price_max = None
            range_status = EvidenceStatus.UNVERIFIED if priced_sample_size > 0 else EvidenceStatus.NOT_OBSERVED
        elif len(distinct_found_currencies) == 1:
            single_curr = next(iter(distinct_found_currencies))
            if priced_sample_size > 0 and priced_without_currency > 0:
                # Some priced products lacked a verified currency -> currency unverified for full range
                price_currency = None
                currency_status = EvidenceStatus.UNVERIFIED
                price_min = None
                price_max = None
                range_status = EvidenceStatus.UNVERIFIED
            else:
                price_currency = single_curr
                currency_status = EvidenceStatus.FOUND
                if priced_sample_size > 0:
                    price_min = min(valid_prices)
                    price_max = max(valid_prices)
                    range_status = EvidenceStatus.FOUND
        else:
            # No currency observed at all -> price range cannot be established reliably
            price_currency = None
            currency_status = EvidenceStatus.NOT_OBSERVED
            price_min = None
            price_max = None
            range_status = EvidenceStatus.UNVERIFIED if priced_sample_size > 0 else EvidenceStatus.NOT_OBSERVED

        # 4. Sampled vs Authoritative total product count
        auth_count, auth_method, auth_url, auth_conf, has_conflicting_auth = self._detect_authoritative_total(
            record_list=record_list,
            sample_size=sample_size,
            manifest=manifest,
            _soups=_soups,
            _json_ld_blocks_by_record=_json_ld_blocks_by_record,
        )

        if auth_count is not None:
            count_type = "authoritative"
            authoritative_product_count = auth_count
            count_status = EvidenceStatus.FOUND
            count_source_url = auth_url or fallback_url
            count_method = auth_method
            count_conf = auth_conf
        else:
            count_type = "sampled"
            authoritative_product_count = None
            count_source_url = (
                price_urls[0] if price_urls else (product_list[0].get("product.url") or fallback_url if product_list else fallback_url)
            )
            count_method = agg_evidence_method
            if sample_size > 0 or has_conflicting_auth:
                count_status = EvidenceStatus.UNVERIFIED
                count_conf = 0.50
            else:
                count_status = EvidenceStatus.NOT_OBSERVED
                count_conf = 1.0

        # Day 18: Missing HTML capture or product structured-data parse failures with 0
        # recovered products must not emit a false-negative NOT_OBSERVED.
        product_parse_errors = [
            e for e in parse_error_list
            if isinstance(e, dict) and e.get("stage") in ("product_json_ld", "html_parse")
        ]
        all_accessible_missing_content = False
        if record_list and has_accessible and not product_list:
            all_accessible_missing_content = True
            for rec in record_list:
                acc = getattr(rec, "access_state", None) or (
                    rec.get("access_state") if isinstance(rec, dict) else None
                )
                if map_access_state(acc) is None:
                    r_html = getattr(rec, "rendered_html", "") or (
                        rec.get("rendered_html", "") if isinstance(rec, dict) else ""
                    )
                    r_txt = getattr(rec, "visible_text", "") or (
                        rec.get("visible_text", "") if isinstance(rec, dict) else ""
                    )
                    if (isinstance(r_html, str) and r_html.strip()) or (
                        isinstance(r_txt, str) and r_txt.strip()
                    ):
                        all_accessible_missing_content = False
                        break

        if product_parse_errors and not product_list and count_status == EvidenceStatus.NOT_OBSERVED:
            err_url = str(product_parse_errors[0].get("source_url") or "") or fallback_url
            return ProductStatistics(
                sample_size=0,
                priced_sample_size=0,
                price_min=None,
                price_max=None,
                price_currency=None,
                extraction_method=None,
                count_type="sampled",
                authoritative_product_count=None,
                records=self._build_inaccessible_records(
                    EvidenceStatus.ERROR, err_url, effective_time
                ),
            )

        if all_accessible_missing_content and count_status == EvidenceStatus.NOT_OBSERVED:
            return ProductStatistics(
                sample_size=0,
                priced_sample_size=0,
                price_min=None,
                price_max=None,
                price_currency=None,
                extraction_method=None,
                count_type="sampled",
                authoritative_product_count=None,
                records=self._build_inaccessible_records(
                    EvidenceStatus.UNAVAILABLE, fallback_url, effective_time
                ),
            )

        # 5. Build canonical EvidenceRecords
        stats_source_url = price_urls[0] if price_urls else fallback_url
        ev_records: dict[str, EvidenceRecord] = {
            "product_count_estimate": EvidenceRecord(
                field="product_count_estimate",
                value=authoritative_product_count,
                status=count_status,
                source_url=count_source_url or fallback_url,
                observed_at=effective_time,
                method=count_method,
                confidence=count_conf,
            ),
            "price_min": EvidenceRecord(
                field="price_min",
                value=price_min if range_status == EvidenceStatus.FOUND else None,
                status=range_status,
                source_url=stats_source_url,
                observed_at=effective_time,
                method=agg_evidence_method,
                confidence=self._range_confidence(extraction_method, range_status),
            ),
            "price_max": EvidenceRecord(
                field="price_max",
                value=price_max if range_status == EvidenceStatus.FOUND else None,
                status=range_status,
                source_url=stats_source_url,
                observed_at=effective_time,
                method=agg_evidence_method,
                confidence=self._range_confidence(extraction_method, range_status),
            ),
            "price_currency": EvidenceRecord(
                field="price_currency",
                value=price_currency if currency_status == EvidenceStatus.FOUND else None,
                status=currency_status,
                source_url=stats_source_url,
                observed_at=effective_time,
                method=agg_evidence_method,
                confidence=self._range_confidence(extraction_method, currency_status),
            ),
        }

        return ProductStatistics(
            sample_size=sample_size,
            priced_sample_size=priced_sample_size,
            price_min=price_min,
            price_max=price_max,
            price_currency=price_currency,
            extraction_method=extraction_method,
            count_type=count_type,
            authoritative_product_count=authoritative_product_count,
            records=ev_records,
        )

    def _detect_authoritative_total(
        self,
        record_list: Sequence[Any],
        sample_size: int,
        manifest: Any,
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
        _json_ld_blocks_by_record: dict[int, Sequence[Any]] | None = None,
    ) -> tuple[int | None, EvidenceMethod, str, float, bool]:
        """Detect explicit authoritative catalog count and verify against CrawlBundle.manifest.

        Returns:
            (authoritative_total_or_None, method, source_url, confidence, had_contradiction)
        """
        candidates: list[tuple[int, EvidenceMethod, str, float, bool]] = []
        has_inaccessible_collection = False
        inaccessible_collection_url = ""

        for rec in record_list:
            rec_url = self._record_url(rec)
            page_type = getattr(rec, "page_type", None)
            if page_type is None and isinstance(rec, dict):
                page_type = rec.get("page_type")
            page_type_str = (
                page_type.value if isinstance(page_type, Enum) else str(page_type or "")
            ).strip().lower()

            access_state = getattr(rec, "access_state", None)
            if access_state is None and isinstance(rec, dict):
                access_state = rec.get("access_state")
            inacc_status = map_access_state(access_state)
            if inacc_status is not None:
                if page_type_str == "collection" or self._is_collection_like_url(rec_url):
                    has_inaccessible_collection = True
                    if not inaccessible_collection_url and rec_url:
                        inaccessible_collection_url = rec_url
                continue

            html = getattr(rec, "rendered_html", "") or (
                rec.get("rendered_html", "") if isinstance(rec, dict) else ""
            )
            visible_text = getattr(rec, "visible_text", "") or (
                rec.get("visible_text", "") if isinstance(rec, dict) else ""
            )

            is_full_catalog_page = self._is_full_catalog_url(rec_url)
            soup: BeautifulSoup | None = _soups.get(id(rec)) if _soups is not None else None
            preparsed_blocks = (
                _json_ld_blocks_by_record.get(id(rec))
                if _json_ld_blocks_by_record is not None
                else None
            )
            if soup is None and preparsed_blocks is None and isinstance(html, str) and html.strip():
                soup = BeautifulSoup(html, "html.parser")

            # 1. JSON-LD CollectionPage / OfferCatalog / SearchResultsPage / full-catalog ItemList
            if preparsed_blocks is not None:
                for parsed in preparsed_blocks:
                    for total, is_catalog_entity in self._extract_json_ld_totals(
                        parsed, page_type_str, is_full_catalog_page
                    ):
                        candidates.append(
                            (total, EvidenceMethod.JSON_LD, rec_url, 0.95, is_full_catalog_page or is_catalog_entity)
                        )
            elif soup is not None:
                for script in soup.find_all(
                    "script",
                    type=lambda t: t and "application/ld+json" in t.lower(),
                ):
                    content = script.string or script.get_text()
                    if not content or not content.strip():
                        continue
                    try:
                        parsed = json.loads(content)
                    except (json.JSONDecodeError, TypeError, ValueError):
                        continue
                    for total, is_catalog_entity in self._extract_json_ld_totals(
                        parsed, page_type_str, is_full_catalog_page
                    ):
                        candidates.append(
                            (total, EvidenceMethod.JSON_LD, rec_url, 0.95, is_full_catalog_page or is_catalog_entity)
                        )

            # 2. Pagination total strictly from collection or full-catalog pages
            #    (never from homepage or generic other pages where mini-carts/widgets live)
            if page_type_str == "collection" or is_full_catalog_page:
                text_sources: list[str] = []
                if isinstance(visible_text, str) and visible_text.strip():
                    text_sources.append(visible_text)
                elif soup is not None:
                    text_sources.append(soup.get_text(" ", strip=True))

                for txt in text_sources:
                    for pat in PAGINATION_TOTAL_PATTERNS:
                        m = pat.search(txt)
                        if m:
                            try:
                                val = int(m.group(1))
                                if val > 0:
                                    candidates.append((val, EvidenceMethod.REGEX, rec_url, 0.85, is_full_catalog_page))
                                    break
                            except ValueError:
                                continue

        if not candidates:
            return None, EvidenceMethod.DOM, "", 1.0, False

        # Distinct candidate counts across pages: conflicting totals (e.g. two collections) cannot
        # both be the store-wide authoritative total.
        distinct_totals = {c[0] for c in candidates}
        if len(distinct_totals) > 1:
            # Only resolve if a single distinct total comes from a full-catalog page AND no
            # sub-collection reported a count larger than that full-catalog total.
            full_catalog_cands = [c for c in candidates if c[4]]
            full_totals = {c[0] for c in full_catalog_cands}
            if len(full_totals) == 1:
                full_val = next(iter(full_totals))
                if all(c[0] <= full_val for c in candidates):
                    best = full_catalog_cands[0]
                else:
                    return None, EvidenceMethod.DOM, candidates[0][2], 0.50, True
            else:
                return None, EvidenceMethod.DOM, candidates[0][2], 0.50, True
        else:
            best = max(candidates, key=lambda c: c[3])

        best_total, best_method, best_url, best_conf, is_full_catalog = best

        # Must not be less than extracted product sample size
        if best_total < sample_size:
            return None, best_method, best_url, 0.50, True

        # If any relevant collection CrawlRecord was inaccessible (Blocked/Unavailable/Error),
        # the catalogue may be incomplete even when manifest is absent or omits failed_urls.
        if has_inaccessible_collection:
            return None, best_method, best_url, 0.50, True

        # A narrow sub-collection page must NOT establish the entire store's product count
        # when the crawl manifest is absent or incomplete.
        if not is_full_catalog and manifest is None:
            return None, best_method, best_url, 0.50, True

        # Check CrawlBundle.manifest for contradictions or incomplete coverage
        if manifest is not None and self._manifest_contradicts(manifest, best_total, is_full_catalog, best_url):
            return None, best_method, best_url, 0.50, True

        return best_total, best_method, best_url, best_conf, False

    def _manifest_contradicts(
        self,
        manifest: Any,
        candidate_total: int,
        is_full_catalog: bool,
        source_url: str = "",
    ) -> bool:
        """Return True if D2 CrawlManifest contradicts candidate_total or shows incomplete catalog coverage."""
        discovered_urls = getattr(manifest, "discovered_urls", None)
        if discovered_urls is None and isinstance(manifest, dict):
            discovered_urls = manifest.get("discovered_urls")
        discovered_urls = [u for u in (discovered_urls or []) if isinstance(u, str)]

        selected_urls = getattr(manifest, "selected_urls", None)
        if selected_urls is None and isinstance(manifest, dict):
            selected_urls = manifest.get("selected_urls")
        selected_urls = [u for u in (selected_urls or []) if isinstance(u, str)]

        total_discovered = getattr(manifest, "total_discovered", None)
        if total_discovered is None and isinstance(manifest, dict):
            total_discovered = manifest.get("total_discovered")

        # 1. Count distinct product-like URLs discovered by D2
        discovered_products = {
            u for u in discovered_urls
            if any(hint in u.lower() for hint in PRODUCT_URL_PATH_HINTS)
        }
        if candidate_total < len(discovered_products):
            return True

        # 2. Failed URLs compromise crawl completeness
        failed_urls = getattr(manifest, "failed_urls", None)
        if failed_urls is None and isinstance(manifest, dict):
            failed_urls = manifest.get("failed_urls")
        if failed_urls:
            return True

        # 3. For a narrow sub-collection (non-full-catalog), verify other relevant collection URLs
        #    were not omitted or skipped. Unrelated pages (/about, /privacy, /blog, /cart) or
        #    individual product URLs alone do not invalidate collection coverage.
        skipped_urls = getattr(manifest, "skipped_urls", None)
        if skipped_urls is None and isinstance(manifest, dict):
            skipped_urls = manifest.get("skipped_urls")
        skipped_list = list(skipped_urls or [])

        if not is_full_catalog:
            norm_source = source_url.rstrip("/").lower()
            selected_set = {u.rstrip("/").lower() for u in selected_urls}

            # Check if other collection URLs were discovered without being selected
            for u in discovered_urls:
                u_norm = u.rstrip("/").lower()
                if u_norm != norm_source and self._is_collection_like_url(u):
                    if not selected_set or u_norm not in selected_set:
                        return True

            for item in skipped_list:
                s_url = str(item.get("url", "") if isinstance(item, dict) else getattr(item, "url", ""))
                reason = str(item.get("reason", "") if isinstance(item, dict) else getattr(item, "reason", "")).lower()
                s_page_type = item.get("page_type", "") if isinstance(item, dict) else getattr(item, "page_type", "")
                s_page_type_str = (
                    s_page_type.value if isinstance(s_page_type, Enum) else str(s_page_type or "")
                ).strip().lower()
                is_collection_skip = (
                    self._is_collection_like_url(s_url)
                    or s_page_type_str == "collection"
                    or "collection" in reason
                    or "category" in reason
                    or "catalog" in reason
                )
                if is_collection_skip:
                    return True

        return False

    def _extract_json_ld_totals(
        self,
        data: Any,
        page_type: str,
        is_full_catalog_page: bool,
    ) -> list[tuple[int, bool]]:
        totals: list[tuple[int, bool]] = []
        if isinstance(data, list):
            for item in data:
                totals.extend(self._extract_json_ld_totals(item, page_type, is_full_catalog_page))
        elif isinstance(data, dict):
            if "@graph" in data:
                totals.extend(self._extract_json_ld_totals(data["@graph"], page_type, is_full_catalog_page))

            raw_type = data.get("@type", "")
            type_list = raw_type if isinstance(raw_type, list) else [raw_type]
            norm_types = {
                str(t).strip().lower().replace("https://schema.org/", "").replace("http://schema.org/", "")
                for t in type_list
            }

            name_str = str(data.get("name") or data.get("headline") or "")
            if WIDGET_LIST_NAMES.search(name_str):
                return totals

            is_offer_catalog = "offercatalog" in norm_types
            is_authoritative_type = bool(
                {"collectionpage", "offercatalog", "searchresultspage"}.intersection(norm_types)
                or ("itemlist" in norm_types and (page_type == "collection" or is_full_catalog_page))
            )
            if is_authoritative_type:
                raw_num = data.get("numberOfItems")
                if isinstance(raw_num, int) and not isinstance(raw_num, bool) and raw_num > 0:
                    totals.append((raw_num, is_offer_catalog))
                elif isinstance(raw_num, str) and raw_num.strip().isdigit():
                    val = int(raw_num.strip())
                    if val > 0:
                        totals.append((val, is_offer_catalog))
        return totals

    def _is_product_url(self, url: str) -> bool:
        if not url:
            return False
        path = urlparse(url).path.lower().rstrip("/")
        return any(hint in path for hint in PRODUCT_URL_PATH_HINTS)

    def _is_collection_like_url(self, url: str) -> bool:
        if not url or self._is_product_url(url):
            return False
        path = urlparse(url).path.lower()
        return any(hint in path for hint in COLLECTION_URL_PATH_HINTS) or self._is_full_catalog_url(url)

    def _is_full_catalog_url(self, url: str) -> bool:
        if not url or self._is_product_url(url):
            return False
        path = urlparse(url).path.lower().rstrip("/")
        return any(path == hint or path.startswith(hint + "/") for hint in FULL_CATALOG_PATH_HINTS)

    def _resolve_extraction_method(
        self,
        products: Sequence[ExtractedProduct],
    ) -> tuple[str | None, EvidenceMethod]:
        if not products:
            return None, EvidenceMethod.DOM

        methods_seen: set[str] = set()
        for prod in products:
            for key in ("product.title", "product.price", "product.url"):
                rec = prod.get_record(key)
                if rec and rec.status == EvidenceStatus.FOUND:
                    methods_seen.add(rec.method.value)
                    break

        if methods_seen == {"json_ld"}:
            return "json_ld", EvidenceMethod.JSON_LD
        if methods_seen == {"dom"}:
            return "dom", EvidenceMethod.DOM
        if len(methods_seen) > 1:
            return "mixed", EvidenceMethod.DOM
        return "dom", EvidenceMethod.DOM

    def _is_valid_price_for_product(self, val: Any, prod: ExtractedProduct) -> bool:
        if not self._is_valid_price(val):
            return False
        if float(val) == 0.0:
            # Only treat $0.00 as a valid price when explicitly evidenced as a free/sample/gift
            # item with a verified currency and non-out-of-stock status; reject unsupported
            # zero-price placeholders so they do not distort price_min.
            curr_rec = prod.get_record("product.currency")
            if not (curr_rec and curr_rec.status == EvidenceStatus.FOUND and curr_rec.value):
                return False
            avail_rec = prod.get_record("product.availability")
            if avail_rec and isinstance(avail_rec.value, str) and "outofstock" in avail_rec.value.lower():
                return False
            title_text = str(prod.get("product.title") or "")
            desc_text = str(prod.get("product.description") or "")
            if not FREE_PRODUCT_KEYWORDS.search(f"{title_text} {desc_text}"):
                return False
        return True

    def _is_valid_price(self, val: Any) -> bool:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return False
        return math.isfinite(val) and val >= 0.0

    def _range_confidence(self, extraction_method: str | None, status: EvidenceStatus) -> float:
        if status == EvidenceStatus.NOT_OBSERVED:
            return 1.0
        if status == EvidenceStatus.UNVERIFIED:
            return 0.50
        if extraction_method == "json_ld":
            return 0.95
        if extraction_method == "mixed":
            return 0.85
        return 0.80

    def _record_url(self, rec: Any) -> str:
        url = getattr(rec, "source_url", "") or getattr(rec, "canonical_url", "")
        if not url and isinstance(rec, dict):
            url = rec.get("source_url") or rec.get("canonical_url", "")
        return str(url or "")

    def _build_inaccessible_records(
        self,
        status: EvidenceStatus,
        source_url: str,
        observed_at: datetime,
    ) -> dict[str, EvidenceRecord]:
        return {
            fld: EvidenceRecord(
                field=fld,
                value=None,
                status=status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            for fld in SUPPORTED_STATISTICS_FIELDS
        }


def extract_product_statistics(
    products: Sequence[ExtractedProduct],
    records: Sequence[Any] = (),
    manifest: Any = None,
    base_url: str = "",
    parse_errors: Sequence[Any] | None = None,
) -> ProductStatistics:
    """Convenience helper to compute ProductStatistics from extracted products and crawl data."""
    return ProductStatisticsExtractor().extract_statistics(
        products=products,
        records=records,
        manifest=manifest,
        base_url=base_url,
        parse_errors=parse_errors,
    )
