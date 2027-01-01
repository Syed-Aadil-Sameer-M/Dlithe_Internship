"""E-Commerce Platform Detector (Developer 3 - Scraping & Detection).

Deterministic technology detection for Shopify, WooCommerce, and Magento using
scripts, asset paths, HTML markers, and public signals.
Strictly adheres to the EvidenceRecord contract and never fabricates or guesses platforms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Sequence

from bs4 import BeautifulSoup

from scraper_detection._html_utils import (
    get_record_field,
    get_record_url,
    has_accessible_capture,
    matches_pattern,
)
from scraper_detection.detection._utils import (
    _BLOCK_COMMENT_RE,
    _LINE_COMMENT_RE,
    _NON_JS_SCRIPT_TYPES,
    extract_url_match_target,
)
from scraper_detection.schemas.evidence import (
    DetectedTechnologyRecord,
    EvidenceMethod,
    EvidenceRecord,
    EvidenceStatus,
    confidence_to_tier,
    map_access_state,
    parse_iso_timestamp,
)

PLATFORM_FIELD_KEY = "platform"
DETECTOR_VERSION = "1.0"
RULE_VERSION = "1.0"


@dataclass(frozen=True)
class PlatformFingerprintRule:
    """Explicit, maintainable definition of a single platform fingerprint rule."""

    platform: str
    signal_type: str  # "script_url", "asset_url", "meta_tag", "html_attribute", "html_class", "inline_script"
    indicator_name: str
    pattern: str
    strength: str  # "strong", "medium", "weak"
    is_regex: bool = False
    method: EvidenceMethod = EvidenceMethod.DOM


@dataclass(frozen=True)
class FingerprintIndicator:
    """Represents a matched fingerprint rule during page inspection."""

    platform: str
    signal_type: str
    indicator_name: str
    matched_value: str
    strength: str  # "strong", "medium", "weak"
    method: EvidenceMethod
    source_url: str = ""
    observed_at: datetime | None = None


# Canonical platform names
PLATFORM_SHOPIFY = "Shopify"
PLATFORM_WOOCOMMERCE = "WooCommerce"
PLATFORM_MAGENTO = "Magento"

# Structured fingerprint dictionary
PLATFORM_RULES: tuple[PlatformFingerprintRule, ...] = (
    # ------------------ SHOPIFY RULES ------------------
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="script_url",
        indicator_name="shopify_cdn_script",
        pattern=r"(?:^|\.)cdn\.shopify\.com/(?:s/files/|shopifycloud/)",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="asset_url",
        indicator_name="shopify_cdn_asset",
        pattern=r"(?:^|\.)cdn\.shopify\.com(?:/|$)",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="meta_tag",
        indicator_name="shopify_meta_wallet",
        pattern="shopify-digital-wallet",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.META,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="meta_tag",
        indicator_name="shopify_meta_checkout_api",
        pattern="shopify-checkout-api-token",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.META,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="inline_script",
        indicator_name="shopify_window_object",
        pattern=r"(?:window\s*\.\s*Shopify\s*=|var\s+Shopify\s*=|Shopify\.theme\s*=)",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.REGEX,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="html_attribute",
        indicator_name="shopify_section_id",
        pattern=r"shopify-section-",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="html_class",
        indicator_name="shopify_section_class",
        pattern=r"(?<![a-zA-Z0-9_-])shopify-section(?![a-zA-Z0-9_-])",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="html_class",
        indicator_name="shopify_payment_button",
        pattern="shopify-payment-button",
        strength="medium",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="html_attribute",
        indicator_name="shopify_data_attribute",
        pattern="data-shopify",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_SHOPIFY,
        signal_type="form_action",
        indicator_name="shopify_cart_add_action",
        pattern="/cart/add",
        strength="weak",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    # ------------------ WOOCOMMERCE RULES ------------------
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="meta_tag",
        indicator_name="woocommerce_generator_meta",
        pattern=r"WooCommerce(?:\s+[\d.]+)?",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.META,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="script_url",
        indicator_name="woocommerce_plugin_script",
        pattern="/wp-content/plugins/woocommerce/",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="asset_url",
        indicator_name="woocommerce_plugin_asset",
        pattern="/wp-content/plugins/woocommerce/",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="html_class",
        indicator_name="woocommerce_body_class",
        pattern=r"\bwoocommerce(?:-page|-no-js)?\b",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="html_class",
        indicator_name="woocommerce_price_amount_class",
        pattern="woocommerce-Price-amount",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="inline_script",
        indicator_name="woocommerce_params_script",
        pattern=r"(?:wc_add_to_cart_params|woocommerce_params|window\.wc\b)",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.REGEX,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="html_class",
        indicator_name="woocommerce_loop_product",
        pattern="woocommerce-loop-product",
        strength="medium",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="html_class",
        indicator_name="wc_block_grid",
        pattern="wc-block-grid",
        strength="medium",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_WOOCOMMERCE,
        signal_type="html_class",
        indicator_name="wp_content_class",
        pattern="wp-content",
        strength="weak",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    # ------------------ MAGENTO RULES ------------------
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="html_attribute",
        indicator_name="magento_data_mage_init",
        pattern="data-mage-init",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="html_attribute",
        indicator_name="magento_text_x_init_script",
        pattern="text/x-magento-init",
        strength="strong",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="script_url",
        indicator_name="magento_static_frontend_script",
        pattern=r"/static/(?:version\d+/)?frontend/",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="script_url",
        indicator_name="magento_mage_js_script",
        pattern=r"mage/(?:cookies|apply/main|translate|common)\.js",
        strength="strong",
        is_regex=True,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="asset_url",
        indicator_name="magento_pub_static_asset",
        pattern="/pub/static/",
        strength="medium",
        is_regex=False,
        method=EvidenceMethod.URL,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="form_attribute",
        indicator_name="magento_form_key",
        pattern="form_key",
        strength="medium",
        is_regex=False,
        method=EvidenceMethod.DOM,
    ),
    PlatformFingerprintRule(
        platform=PLATFORM_MAGENTO,
        signal_type="html_class",
        indicator_name="magento_body_view_class",
        pattern=r"\b(?:catalog-product-view|catalog-category-view|cms-index-index)\b",
        strength="weak",
        is_regex=True,
        method=EvidenceMethod.DOM,
    ),
)


@dataclass
class PlatformDetectionResult:
    """Outcome of e-commerce platform detection containing evidence and matched indicators."""

    evidence: EvidenceRecord
    platform: str | None
    matched_indicators: list[FingerprintIndicator] = field(default_factory=list)
    confidence_breakdown: dict[str, Any] = field(default_factory=dict)
    detected_technologies: list[DetectedTechnologyRecord] = field(default_factory=list)
    raw_indicators: list[FingerprintIndicator] = field(default_factory=list)
    detector_version: str = DETECTOR_VERSION
    rule_version: str = RULE_VERSION

    def to_evidence(self) -> EvidenceRecord:
        return self.evidence

    def to_detected_technologies(self) -> list[DetectedTechnologyRecord]:
        return list(self.detected_technologies)

    @property
    def is_found(self) -> bool:
        return self.evidence.status == EvidenceStatus.FOUND

    @property
    def is_unverified(self) -> bool:
        return self.evidence.status == EvidenceStatus.UNVERIFIED


class PlatformDetector:
    """Deterministic platform detector for Shopify, WooCommerce, and Magento."""

    def __init__(self, rules: Sequence[PlatformFingerprintRule] = PLATFORM_RULES) -> None:
        self.rules = tuple(rules)

    def detect_from_html(
        self,
        html: str,
        source_url: str = "",
        observed_at: datetime | None = None,
        script_urls: Sequence[str] | None = None,
        *,
        _soup: BeautifulSoup | None = None,
    ) -> PlatformDetectionResult:
        """Detect e-commerce platform from rendered HTML and asset URLs."""
        if observed_at is None:
            observed_at = datetime.now(timezone.utc)

        if (not html or not html.strip()) and not script_urls:
            empty_evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            return PlatformDetectionResult(
                evidence=empty_evidence,
                platform=None,
                matched_indicators=[],
                confidence_breakdown={"total_matches": 0},
            )

        soup = _soup if _soup is not None else BeautifulSoup(html or "", "html.parser")

        # 1. Collect all matching indicators across all platform rules
        matched_indicators = self._collect_matched_indicators(
            soup, html or "", script_urls, source_url=source_url, observed_at=observed_at
        )

        # 2. Score platforms and determine primary candidate
        result = self._evaluate_platform_scores(
            matched_indicators=matched_indicators,
            source_url=source_url,
            observed_at=observed_at,
            raw_indicators=matched_indicators,
        )

        return result

    def detect_from_crawl_record(
        self,
        record: Any,
        *,
        _soup: BeautifulSoup | None = None,
    ) -> PlatformDetectionResult:
        """Detect platform from a D2 CrawlRecord object, dict, or duck-type."""
        now = datetime.now(timezone.utc)
        if record is None:
            return self.detect_from_html("", "", now)

        access_state = get_record_field(record, "access_state")
        access_state_str = (
            access_state.value
            if isinstance(access_state, Enum)
            else str(access_state or "Accessible")
        )
        source_url = get_record_url(record)
        observed_at = parse_iso_timestamp(get_record_field(record, "fetch_timestamp")) or now

        # Inaccessible / non-accessible pages yield their preserved status
        inaccessible_status = map_access_state(access_state)
        if inaccessible_status is not None:
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=None,
                status=inaccessible_status,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            return PlatformDetectionResult(
                evidence=evidence,
                platform=None,
                matched_indicators=[],
                confidence_breakdown={"reason": f"Page access state is {access_state_str}"},
            )

        if not has_accessible_capture(record, include_scripts=True):
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=None,
                status=EvidenceStatus.UNAVAILABLE,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            return PlatformDetectionResult(
                evidence=evidence,
                platform=None,
                matched_indicators=[],
                confidence_breakdown={"reason": "Accessible record lacked HTML, visible text, and script URLs"},
            )

        html = get_record_field(record, "rendered_html", "") or ""
        script_urls = get_record_field(record, "script_urls")

        return self.detect_from_html(
            html=html,
            source_url=source_url,
            observed_at=observed_at,
            script_urls=script_urls,
            _soup=_soup,
        )

    def detect_from_crawl_records(
        self,
        records: Iterable[Any],
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
    ) -> PlatformDetectionResult:
        """Aggregate platform detection indicators across multiple CrawlRecords (e.g. CrawlBundle)."""
        all_matched_indicators: list[FingerprintIndicator] = []
        best_source_url = ""
        earliest_time: datetime | None = None
        now = datetime.now(timezone.utc)
        record_count = 0
        has_accessible = False
        has_accessible_capture_any = False
        has_blocked = False
        has_unavailable = False
        has_error = False

        for rec in records:
            record_count += 1
            access_state = get_record_field(rec, "access_state")
            rec_dt = parse_iso_timestamp(get_record_field(rec, "fetch_timestamp"))
            if rec_dt is not None:
                if earliest_time is None or rec_dt < earliest_time:
                    earliest_time = rec_dt

            inaccessible_status = map_access_state(access_state)
            if inaccessible_status is None:
                has_accessible = True
                if has_accessible_capture(rec, include_scripts=True):
                    has_accessible_capture_any = True
            elif inaccessible_status == EvidenceStatus.BLOCKED:
                has_blocked = True
            elif inaccessible_status == EvidenceStatus.UNAVAILABLE:
                has_unavailable = True
            elif inaccessible_status == EvidenceStatus.ERROR:
                has_error = True

            rec_soup = _soups.get(id(rec)) if _soups is not None else None
            res = self.detect_from_crawl_record(rec, _soup=rec_soup)
            if not best_source_url and res.evidence.source_url:
                best_source_url = res.evidence.source_url

            if res.matched_indicators:
                all_matched_indicators.extend(res.matched_indicators)

        effective_time = earliest_time if earliest_time is not None else now

        # If no records had accessible usable content and no indicators were found, aggregate by priority:
        # Blocked > Unavailable > Error
        if record_count > 0 and (not has_accessible or not has_accessible_capture_any) and not all_matched_indicators:
            if has_blocked:
                aggregate_status = EvidenceStatus.BLOCKED
            elif has_unavailable or has_accessible:
                aggregate_status = EvidenceStatus.UNAVAILABLE
            else:
                aggregate_status = EvidenceStatus.ERROR

            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=None,
                status=aggregate_status,
                source_url=best_source_url,
                observed_at=effective_time,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            return PlatformDetectionResult(
                evidence=evidence,
                platform=None,
                matched_indicators=[],
                confidence_breakdown={"platform_scores": {}},
            )

        # Preserve every per-page observation (distinct source_url / signal / value)
        raw_seen_keys: set[tuple[str, str, str, str, str]] = set()
        raw_indicators: list[FingerprintIndicator] = []
        # Deduplicate indicators by (platform, indicator_name, matched_value) for scoring stability
        seen_keys: set[tuple[str, str, str]] = set()
        deduped_indicators: list[FingerprintIndicator] = []
        for ind in all_matched_indicators:
            raw_key = (
                ind.platform,
                ind.source_url,
                ind.signal_type,
                ind.indicator_name,
                ind.matched_value,
            )
            if raw_key not in raw_seen_keys:
                raw_seen_keys.add(raw_key)
                raw_indicators.append(ind)

            key = (ind.platform, ind.indicator_name, ind.matched_value)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_indicators.append(ind)

        matched_source_url = next(
            (ind.source_url for ind in raw_indicators if ind.source_url),
            best_source_url,
        )

        return self._evaluate_platform_scores(
            matched_indicators=deduped_indicators,
            source_url=matched_source_url,
            observed_at=effective_time,
            raw_indicators=raw_indicators,
        )

    def detect_from_crawl_bundle(
        self,
        crawl_bundle: Any,
        *,
        _soups: dict[int, BeautifulSoup] | None = None,
    ) -> PlatformDetectionResult:
        """Detect platform from a CrawlBundle or record collection."""
        records = getattr(crawl_bundle, "records", None)
        if records is None and isinstance(crawl_bundle, dict):
            records = crawl_bundle.get("records")
        if records is None and isinstance(crawl_bundle, (list, tuple)):
            records = crawl_bundle
        return self.detect_from_crawl_records(records or [], _soups=_soups)

    def _collect_matched_indicators(
        self,
        soup: BeautifulSoup,
        raw_html: str,
        extra_script_urls: Sequence[str] | None = None,
        source_url: str = "",
        observed_at: datetime | None = None,
    ) -> list[FingerprintIndicator]:
        """Inspect HTML, scripts, assets, and metadata against all platform rules."""
        matched: list[FingerprintIndicator] = []
        matched_script_urls_by_platform: dict[str, set[str]] = {}

        # Single DOM pass to gather scripts, links, meta tags, inline JS, classes, attrs, and forms
        raw_script_srcs: list[str] = []
        raw_link_hrefs: list[str] = []
        meta_tags: list[Any] = []
        inline_chunks: list[str] = []
        body_classes = ""
        class_strings: list[str] = []
        attr_entries: list[tuple[str, str, str]] = []
        form_actions: list[str] = []
        form_inputs: list[tuple[str, str]] = []

        for el in soup.find_all(True):
            tag_name = el.name
            if tag_name == "script":
                src = el.get("src")
                if src:
                    stripped_src = str(src).strip()
                    if stripped_src:
                        raw_script_srcs.append(stripped_src)
                else:
                    script_type = str(el.get("type") or "").strip().lower()
                    if script_type not in _NON_JS_SCRIPT_TYPES:
                        raw_js = el.string or el.get_text()
                        if raw_js and raw_js.strip():
                            stripped_js = _BLOCK_COMMENT_RE.sub(" ", raw_js)
                            stripped_js = _LINE_COMMENT_RE.sub("", stripped_js)
                            if stripped_js.strip():
                                inline_chunks.append(stripped_js)
            elif tag_name == "link":
                href = el.get("href")
                if href:
                    stripped_href = str(href).strip()
                    if stripped_href:
                        raw_link_hrefs.append(stripped_href)
            elif tag_name == "meta":
                meta_tags.append(el)
            elif tag_name == "form":
                action = el.get("action")
                if action is not None:
                    form_actions.append(str(action))
            elif tag_name == "input" and el.find_parent("form") is not None:
                inp_name = str(el.get("name") or "").strip().lower()
                inp_str = " ".join(f"{k}={v}" for k, v in el.attrs.items())
                form_inputs.append((inp_name, inp_str))

            cls_val = el.get("class")
            if cls_val:
                cls_str = " ".join(cls_val) if isinstance(cls_val, list) else str(cls_val)
                if tag_name == "body" and not body_classes:
                    body_classes = cls_str
                if cls_str:
                    class_strings.append(cls_str)

            for attr_name, attr_val in el.attrs.items():
                attr_val_str = " ".join(str(v) for v in attr_val) if isinstance(attr_val, list) else str(attr_val)
                attr_entries.append((attr_name, attr_val_str, f"{attr_name}={attr_val_str}"))

        if extra_script_urls:
            raw_script_srcs.extend(s.strip() for s in extra_script_urls if s and s.strip())
        script_srcs = list(dict.fromkeys(raw_script_srcs))
        link_hrefs = list(dict.fromkeys(raw_link_hrefs))
        all_asset_urls = script_srcs + link_hrefs
        inline_scripts_blob = "\n".join(inline_chunks)

        for rule in self.rules:
            # 1. script_url rules
            if rule.signal_type == "script_url":
                first_match: str | None = None
                for src in script_srcs:
                    if self._matches_pattern(extract_url_match_target(src), rule.pattern, rule.is_regex):
                        matched_script_urls_by_platform.setdefault(rule.platform, set()).add(src.lower())
                        if first_match is None:
                            first_match = src
                if first_match is not None:
                    matched.append(
                        FingerprintIndicator(
                            platform=rule.platform,
                            signal_type=rule.signal_type,
                            indicator_name=rule.indicator_name,
                            matched_value=first_match,
                            strength=rule.strength,
                            method=rule.method,
                            source_url=source_url,
                            observed_at=observed_at,
                        )
                    )

            # 2. asset_url rules (skip if identical underlying URL already matched script_url)
            elif rule.signal_type == "asset_url":
                already_matched_scripts = matched_script_urls_by_platform.get(rule.platform, set())
                for asset in all_asset_urls:
                    if asset.lower() in already_matched_scripts:
                        continue
                    if self._matches_pattern(extract_url_match_target(asset), rule.pattern, rule.is_regex):
                        matched.append(
                            FingerprintIndicator(
                                platform=rule.platform,
                                signal_type=rule.signal_type,
                                indicator_name=rule.indicator_name,
                                matched_value=asset,
                                strength=rule.strength,
                                method=rule.method,
                                source_url=source_url,
                                observed_at=observed_at,
                            )
                        )
                        break

            # 3. meta_tag rules
            elif rule.signal_type == "meta_tag":
                for meta in meta_tags:
                    if rule.indicator_name == "woocommerce_generator_meta":
                        if str(meta.get("name") or "").strip().lower() != "generator":
                            continue
                    elif rule.indicator_name in ("shopify_meta_wallet", "shopify_meta_checkout_api"):
                        meta_identity = f"{meta.get('name') or ''} {meta.get('id') or ''}"
                        if not self._matches_pattern(meta_identity, rule.pattern, rule.is_regex):
                            continue
                    meta_str = " ".join(
                        f"{k}={v}" for k, v in meta.attrs.items() if isinstance(v, str)
                    )
                    if self._matches_pattern(meta_str, rule.pattern, rule.is_regex):
                        matched.append(
                            FingerprintIndicator(
                                platform=rule.platform,
                                signal_type=rule.signal_type,
                                indicator_name=rule.indicator_name,
                                matched_value=meta_str,
                                strength=rule.strength,
                                method=rule.method,
                                source_url=source_url,
                                observed_at=observed_at,
                            )
                        )
                        break

            # 4. inline_script rules
            elif rule.signal_type == "inline_script":
                if inline_scripts_blob and self._matches_pattern(inline_scripts_blob, rule.pattern, rule.is_regex):
                    matched.append(
                        FingerprintIndicator(
                            platform=rule.platform,
                            signal_type=rule.signal_type,
                            indicator_name=rule.indicator_name,
                            matched_value=rule.pattern,
                            strength=rule.strength,
                            method=rule.method,
                            source_url=source_url,
                            observed_at=observed_at,
                        )
                    )

            # 5. html_class rules
            elif rule.signal_type == "html_class":
                if self._matches_pattern(body_classes, rule.pattern, rule.is_regex):
                    matched.append(
                        FingerprintIndicator(
                            platform=rule.platform,
                            signal_type=rule.signal_type,
                            indicator_name=rule.indicator_name,
                            matched_value=body_classes,
                            strength=rule.strength,
                            method=rule.method,
                            source_url=source_url,
                            observed_at=observed_at,
                        )
                    )
                elif rule.indicator_name != "woocommerce_body_class":
                    for cls_str in class_strings:
                        if self._matches_pattern(cls_str, rule.pattern, rule.is_regex):
                            matched.append(
                                FingerprintIndicator(
                                    platform=rule.platform,
                                    signal_type=rule.signal_type,
                                    indicator_name=rule.indicator_name,
                                    matched_value=cls_str,
                                    strength=rule.strength,
                                    method=rule.method,
                                    source_url=source_url,
                                    observed_at=observed_at,
                                )
                            )
                            break

            # 6. html_attribute rules
            elif rule.signal_type == "html_attribute":
                for attr_name, attr_val_str, full_attr in attr_entries:
                    if rule.indicator_name == "shopify_section_id":
                        is_match = attr_name.lower() == "id" and attr_val_str.startswith("shopify-section-")
                    elif rule.indicator_name == "shopify_data_attribute":
                        lower_attr = attr_name.lower()
                        is_match = lower_attr == "data-shopify" or lower_attr.startswith("data-shopify-")
                    else:
                        is_match = self._matches_pattern(full_attr, rule.pattern, rule.is_regex) or self._matches_pattern(attr_name, rule.pattern, rule.is_regex)

                    if is_match:
                        matched.append(
                            FingerprintIndicator(
                                platform=rule.platform,
                                signal_type=rule.signal_type,
                                indicator_name=rule.indicator_name,
                                matched_value=full_attr,
                                strength=rule.strength,
                                method=rule.method,
                                source_url=source_url,
                                observed_at=observed_at,
                            )
                        )
                        break

            # 7. form_action or form_attribute rules
            elif rule.signal_type == "form_action":
                for action in form_actions:
                    if self._matches_pattern(extract_url_match_target(action), rule.pattern, rule.is_regex):
                        matched.append(
                            FingerprintIndicator(
                                platform=rule.platform,
                                signal_type=rule.signal_type,
                                indicator_name=rule.indicator_name,
                                matched_value=action,
                                strength=rule.strength,
                                method=rule.method,
                                source_url=source_url,
                                observed_at=observed_at,
                            )
                        )
                        break
            elif rule.signal_type == "form_attribute":
                for inp_name, inp_str in form_inputs:
                    if rule.indicator_name == "magento_form_key":
                        is_match = inp_name == "form_key"
                    else:
                        is_match = self._matches_pattern(inp_str, rule.pattern, rule.is_regex)
                    if is_match:
                        matched.append(
                            FingerprintIndicator(
                                platform=rule.platform,
                                signal_type=rule.signal_type,
                                indicator_name=rule.indicator_name,
                                matched_value=inp_str,
                                strength=rule.strength,
                                method=rule.method,
                                source_url=source_url,
                                observed_at=observed_at,
                            )
                        )
                        break

        return matched

    def _matches_pattern(self, target: str, pattern: str, is_regex: bool) -> bool:
        """Match pattern against target string deterministically."""
        return matches_pattern(target, pattern, is_regex)

    def _evaluate_platform_scores(
        self,
        matched_indicators: list[FingerprintIndicator],
        source_url: str,
        observed_at: datetime,
        raw_indicators: list[FingerprintIndicator] | None = None,
    ) -> PlatformDetectionResult:
        """Group indicators by platform, calculate confidence, and assign EvidenceStatus."""
        effective_raw = raw_indicators if raw_indicators is not None else matched_indicators
        if not matched_indicators:
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=None,
                status=EvidenceStatus.NOT_OBSERVED,
                source_url=source_url,
                observed_at=observed_at,
                method=EvidenceMethod.DOM,
                confidence=1.0,
            )
            return PlatformDetectionResult(
                evidence=evidence,
                platform=None,
                matched_indicators=[],
                confidence_breakdown={"platform_scores": {}},
                raw_indicators=[],
                detector_version=DETECTOR_VERSION,
                rule_version=RULE_VERSION,
            )

        # Group indicators by platform
        platform_groups: dict[str, list[FingerprintIndicator]] = {}
        for ind in matched_indicators:
            platform_groups.setdefault(ind.platform, []).append(ind)

        platform_scores: dict[str, dict[str, Any]] = {}
        for plat, inds in platform_groups.items():
            strong_count = sum(1 for i in inds if i.strength == "strong")
            medium_count = sum(1 for i in inds if i.strength == "medium")
            weak_count = sum(1 for i in inds if i.strength == "weak")

            confidence = self._compute_platform_confidence(
                strong=strong_count,
                medium=medium_count,
                weak=weak_count,
            )

            # Determine dominant method from indicators
            method_counts: dict[EvidenceMethod, int] = {}
            for i in inds:
                method_counts[i.method] = method_counts.get(i.method, 0) + (3 if i.strength == "strong" else 1)
            dominant_method = max(method_counts.items(), key=lambda pair: pair[1])[0]

            platform_scores[plat] = {
                "strong": strong_count,
                "medium": medium_count,
                "weak": weak_count,
                "confidence": confidence,
                "dominant_method": dominant_method,
                "indicators": inds,
            }

        # Sort platforms by confidence descending
        sorted_candidates = sorted(
            platform_scores.items(),
            key=lambda item: item[1]["confidence"],
            reverse=True,
        )

        top_platform, top_info = sorted_candidates[0]
        top_conf = top_info["confidence"]
        top_method = top_info["dominant_method"]

        # Conflict check: If multiple platforms both have strong signals
        strong_platforms = [
            p for p, info in platform_scores.items() if info["strong"] >= 1
        ]
        if len(strong_platforms) > 1:
            # Conflicting evidence -> UNVERIFIED
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=top_platform,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=top_method,
                confidence=0.50,
            )
            return PlatformDetectionResult(
                evidence=evidence,
                platform=top_platform,
                matched_indicators=matched_indicators,
                confidence_breakdown={
                    "platform_scores": platform_scores,
                    "conflict": True,
                    "reason": f"Conflicting strong signals for {strong_platforms}",
                },
                raw_indicators=list(effective_raw),
                detector_version=DETECTOR_VERSION,
                rule_version=RULE_VERSION,
            )

        top_raw_indicators = [
            ind for ind in effective_raw if ind.platform == top_platform
        ] or list(top_info["indicators"])

        # Sufficient evidence check:
        # Requires at least 1 strong signal or >= 2 medium signals (confidence >= 0.70)
        detected_technologies: list[DetectedTechnologyRecord] = []
        if top_conf >= 0.70 and top_info["strong"] >= 1 or (top_info["medium"] >= 2):
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=top_platform,
                status=EvidenceStatus.FOUND,
                source_url=source_url,
                observed_at=observed_at,
                method=top_method,
                confidence=top_conf,
            )
            tech_source_url = next(
                (i.source_url for i in top_raw_indicators if i.source_url),
                source_url,
            )
            tech_evidence = "; ".join(
                f"{i.signal_type}:{i.indicator_name}={i.matched_value}"
                for i in top_info["indicators"]
            )[:500]
            detected_technologies.append(
                DetectedTechnologyRecord(
                    category="ecommerce",
                    name=top_platform,
                    confidence=confidence_to_tier(top_conf),
                    evidence=tech_evidence or top_platform,
                    source_url=tech_source_url,
                )
            )
        else:
            # Ambiguous or weak evidence (e.g. only 1 medium or 1 weak signal) -> UNVERIFIED
            evidence = EvidenceRecord(
                field=PLATFORM_FIELD_KEY,
                value=top_platform,
                status=EvidenceStatus.UNVERIFIED,
                source_url=source_url,
                observed_at=observed_at,
                method=top_method,
                confidence=top_conf,
            )

        return PlatformDetectionResult(
            evidence=evidence,
            platform=top_platform,
            matched_indicators=top_info["indicators"],
            confidence_breakdown={
                "platform_scores": platform_scores,
                "conflict": False,
            },
            detected_technologies=detected_technologies,
            raw_indicators=top_raw_indicators,
            detector_version=DETECTOR_VERSION,
            rule_version=RULE_VERSION,
        )

    def _compute_platform_confidence(
        self,
        strong: int,
        medium: int,
        weak: int,
    ) -> float:
        """Deterministic confidence score between 0.0 and 1.0 based on signal strength."""
        if strong >= 2:
            conf = 0.95 + min(0.03, medium * 0.01)
        elif strong == 1:
            conf = 0.85 + min(0.10, medium * 0.05 + weak * 0.02)
        elif medium >= 2:
            conf = 0.75 + min(0.15, (medium - 2) * 0.05 + weak * 0.02)
        elif medium == 1:
            conf = 0.55 + min(0.05, weak * 0.02)
        elif weak >= 1:
            conf = 0.35 + min(0.10, (weak - 1) * 0.05)
        else:
            conf = 0.0

        return round(min(conf, 1.0), 2)


def detect_ecommerce_platform(
    html: str,
    source_url: str = "",
    observed_at: datetime | None = None,
    script_urls: Sequence[str] | None = None,
) -> PlatformDetectionResult:
    """Convenience helper to detect e-commerce platform from HTML."""
    detector = PlatformDetector()
    return detector.detect_from_html(
        html=html,
        source_url=source_url,
        observed_at=observed_at,
        script_urls=script_urls,
    )
