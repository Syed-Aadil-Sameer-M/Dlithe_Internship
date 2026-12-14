"""Safe Crawler orchestrator coordinating BrowserFactory, CrawlPolicy, and CrawlBundle generation."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import random
import time
from typing import Any
from urllib.parse import urljoin, urlparse

from browser_automation.bundle import (
    CrawlBundle,
    CrawlRecord,
    CrawlManifest,
    PageType,
    AccessState,
    ObservationMetadata,
    TriState,
)
from browser_automation.classifier import classify_access_state
from browser_automation.discovery import (
    HomepageLinkEvidence,
    discover_and_select_pages,
    classify_page_type,
)
from browser_automation.exceptions import (
    PolicyViolationError,
    UrlGuardError,
    RobotsDisallowedError,
    ResourceLimitExceededError,
    UnsupportedContentTypeError,
    NavigationSecurityError,
)
from browser_automation.factory import BrowserFactory
from browser_automation.guard import BaseUrlGuard, FailClosedUrlGuard
from browser_automation.inspector import inspect_page_dom
from browser_automation.logging import logger
from browser_automation.diagnostics import CrawlDiagnostics, PageTiming
from browser_automation.policy import (
    CrawlPolicy,
    get_origin,
    normalize_url,
    parse_retry_after,
)
from browser_automation.robots import RobotsPolicy
from browser_automation.config import BrowserContextConfig, BrowserLaunchConfig


ALLOWED_MEDIA_TYPES = {
    "text/html",
    "application/xhtml+xml",
}

RETRYABLE_HTTP_STATUSES = {408, 429, 500, 502, 503, 504}
DIRECT_BLOCK_HTTP_STATUSES = {401, 403, 429}


def _unknown_observation(
    extra_signals: dict[str, Any] | None = None,
) -> ObservationMetadata:
    """Return an ObservationMetadata with all signals marked UNKNOWN."""
    return ObservationMetadata(
        newsletter_form=TriState.UNKNOWN,
        email_input=TriState.UNKNOWN,
        phone_input=TriState.UNKNOWN,
        promotional_popup=TriState.UNKNOWN,
        dialog_modal=TriState.UNKNOWN,
        cookie_banner=TriState.UNKNOWN,
        extra_signals=extra_signals or {},
    )


class _OriginPacer:
    """Sequential per-origin request pacing and temporary pause state."""

    def __init__(
        self,
        interval: float,
        clock=time.monotonic,
        sleeper=asyncio.sleep,
    ):
        self.interval = interval
        self._clock = clock
        self._sleeper = sleeper
        self._next_request_at: dict[str, float] = {}
        self._paused_until: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def pause(self, origin: str, delay: float) -> None:
        paused_until = self._clock() + delay
        self._paused_until[origin] = max(
            self._paused_until.get(origin, 0.0), paused_until
        )

    async def wait(self, origin: str, deadline: float) -> bool:
        lock = self._locks.setdefault(origin, asyncio.Lock())
        async with lock:
            now = self._clock()
            ready_at = max(
                self._next_request_at.get(origin, now),
                self._paused_until.get(origin, now),
            )
            delay = max(0.0, ready_at - now)
            if delay >= deadline - now:
                return False
            if delay:
                await self._sleeper(delay)
            now = self._clock()
            if now >= deadline:
                return False
            self._next_request_at[origin] = now + self.interval
            return True


def parse_and_validate_media_type(raw_content_type: str | None) -> tuple[bool, str]:
    """Parse HTTP Content-Type header and strictly validate media type.

    Returns (is_valid, media_type).
    Only 'text/html' and 'application/xhtml+xml' are permitted.
    """
    if not raw_content_type or not raw_content_type.strip():
        return False, "missing"

    # Extract base media type before ';' (parameters like charset)
    media_type = raw_content_type.split(";")[0].strip().lower()
    return media_type in ALLOWED_MEDIA_TYPES, media_type


def _enforce_declared_response_size(
    headers: Any,
    max_response_size_bytes: int,
    response_label: str = "Response",
) -> None:
    """Reject a response whose valid Content-Length exceeds the configured limit."""
    raw_length = headers.get("content-length")
    if raw_length is None:
        return

    raw_length = raw_length.strip()
    if not raw_length or not raw_length.isascii() or not raw_length.isdecimal():
        logger.warning("Malformed Content-Length header encountered: %s", raw_length)
        return

    try:
        content_length = int(raw_length)
    except ValueError:
        logger.warning("Malformed Content-Length header encountered: %s", raw_length)
        return

    if content_length > max_response_size_bytes:
        raise ResourceLimitExceededError(
            f"{response_label} Content-Length ({content_length} bytes) exceeded "
            f"maximum ({max_response_size_bytes} bytes)"
        )


class SafeCrawler:
    """Safe crawler for serial crawl execution.

    An instance is stateful and supports one crawl at a time. Concurrent crawls
    require separate SafeCrawler instances with separate BrowserFactory
    instances; ``last_diagnostics`` describes the current serial crawl.
    """

    def __init__(
        self,
        policy: CrawlPolicy | None = None,
        url_guard: BaseUrlGuard | None = None,
        factory: BrowserFactory | None = None,
    ):
        self.policy = policy or CrawlPolicy()
        self.url_guard = url_guard or FailClosedUrlGuard()

        # If factory not provided, configure it with the policy's user_agent and timeouts
        if factory is None:
            ctx_config = BrowserContextConfig(
                user_agent=self.policy.user_agent,
                navigation_timeout_ms=int(self.policy.page_timeout_seconds * 1000),
            )
            self.factory = BrowserFactory(context_config=ctx_config)
        else:
            self.factory = factory
            # Ensure user-agent is synchronized if context_config exists
            if hasattr(self.factory, "context_config") and not self.factory.context_config.user_agent:
                object.__setattr__(self.factory.context_config, "user_agent", self.policy.user_agent)

        self.robots_policy = RobotsPolicy(
            user_agent=self.policy.user_agent,
            fail_closed_on_error=self.policy.fail_closed_on_robots_error,
        )
        self._origin_pacer = _OriginPacer(self.policy.polite_delay_seconds)
        self.last_diagnostics: CrawlDiagnostics | None = None

    def _retry_delay(self, retry_number: int) -> float:
        exponent = min(max(0, retry_number - 1), 30)
        backoff_cap = min(
            self.policy.max_retry_delay_seconds,
            self.policy.retry_backoff_base_seconds * (2**exponent),
        )
        return random.uniform(backoff_cap * 0.5, backoff_cap)

    async def fetch_robots_txt(self, base_url: str, total_deadline: float) -> None:
        """Fetch and parse robots.txt for the site if enabled, within remaining budget."""
        if not self.policy.respect_robots_txt:
            return

        robots_url = RobotsPolicy.get_robots_url(base_url)
        origin = get_origin(base_url)

        try:
            # 1. Validate initial robots.txt URL with SSRF Guard and same-origin check
            self.policy.enforce_navigation_policy(
                target_url=robots_url,
                base_origin=origin,
                url_guard=self.url_guard,
                robots_policy=None,  # Do not check robots rules on robots.txt itself
            )

            page = self.factory.page
            if page is None:
                raise RuntimeError("Browser page not ready for robots.txt fetch")

            request_context = page.request
            current_url = robots_url
            redirect_count = 0

            while True:
                remaining_budget = total_deadline - time.monotonic()
                if remaining_budget <= 0:
                    self.robots_policy.record_fetch_failure(
                        origin, "Crawl deadline expired during robots fetch"
                    )
                    return

                if not await self._origin_pacer.wait(origin, total_deadline):
                    self.robots_policy.record_fetch_failure(
                        origin, "Crawl deadline expired while waiting for origin pacing"
                    )
                    return
                remaining_budget = total_deadline - time.monotonic()
                timeout_ms = int(min(self.policy.page_timeout_seconds, remaining_budget) * 1000)
                if timeout_ms <= 0:
                    self.robots_policy.record_fetch_failure(
                        origin, "Crawl deadline expired before robots fetch"
                    )
                    return

                response = await request_context.get(
                    current_url,
                    timeout=timeout_ms,
                    max_redirects=0,
                    headers={"User-Agent": self.policy.user_agent},
                )
                try:
                    status = response.status
                    if status in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            self.robots_policy.record_fetch_failure(
                                origin, f"HTTP {status} redirect has no Location header"
                            )
                            return
                        if redirect_count >= self.policy.max_redirects:
                            self.robots_policy.record_fetch_failure(
                                origin,
                                f"Robots.txt exceeded max redirects ({self.policy.max_redirects})",
                            )
                            return

                        current_url = urljoin(current_url, location)
                        self.policy.enforce_navigation_policy(
                            target_url=current_url,
                            base_origin=origin,
                            url_guard=self.url_guard,
                            robots_policy=None,
                        )
                        redirect_count += 1
                        continue

                    if status == 200:
                        _enforce_declared_response_size(
                            response.headers,
                            self.policy.max_response_size_bytes,
                            "Robots.txt",
                        )

                        raw_body = await response.body()
                        if len(raw_body) > self.policy.max_response_size_bytes:
                            self.robots_policy.record_fetch_failure(
                                origin,
                                f"Robots.txt body size ({len(raw_body)} bytes) exceeded limit",
                            )
                            return

                        self.robots_policy.parse_robots_txt_content(
                            origin, raw_body.decode("utf-8", errors="replace")
                        )
                    elif status in (404, 410):
                        self.robots_policy.parse_robots_txt_content(origin, "")
                    elif status in (401, 403, 429):
                        self.robots_policy.record_fetch_failure(
                            origin, f"HTTP Access Denied/Throttled: {status}"
                        )
                    else:
                        self.robots_policy.record_fetch_failure(origin, f"HTTP {status}")
                    return
                finally:
                    await response.dispose()

        except Exception as e:
            self.robots_policy.record_fetch_failure(origin, str(e))

    async def crawl_site(self, base_url: str) -> CrawlBundle:
        """Orchestrate safe crawling of the target store wrapped by asyncio timeout enforcing total deadline."""
        start_time = datetime.now(timezone.utc).isoformat()
        start_clock = time.monotonic()
        total_deadline = start_clock + self.policy.max_total_duration_seconds
        base_origin = ""

        diagnostics = CrawlDiagnostics(
            base_url=base_url,
            start_time_iso=start_time,
            start_monotonic=start_clock,
        )
        self.last_diagnostics = diagnostics

        records: list[CrawlRecord] = []
        skipped_urls: list[dict[str, str]] = []
        failed_urls: list[dict[str, str]] = []
        all_discovered: list[str] = []
        selected_urls_manifest: list[str] = []

        try:
            # Wrap the entire crawl execution in asyncio.timeout
            base_origin = get_origin(base_url)
            all_discovered.append(normalize_url(base_url))
            async with asyncio.timeout(self.policy.max_total_duration_seconds):
                async with self.factory:
                    await self.factory.create_context()
                    page = await self.factory.create_page()

                    # 1. Fetch robots.txt with deadline check
                    if time.monotonic() >= total_deadline:
                        failed_urls.append({"url": base_url, "error": "Total crawl deadline expired before robots fetch"})
                        return self._build_bundle(base_url, start_time, records, all_discovered, selected_urls_manifest, skipped_urls, failed_urls)

                    robots_start = time.monotonic()
                    await self.fetch_robots_txt(base_url, total_deadline)
                    diagnostics.robots_fetch_duration_ms = max(0.0, (time.monotonic() - robots_start) * 1000)

                    # 2. Enforce initial policy on base_url
                    try:
                        norm_base = self.policy.enforce_navigation_policy(
                            target_url=base_url,
                            base_origin=base_origin,
                            url_guard=self.url_guard,
                            robots_policy=self.robots_policy,
                        )
                    except Exception as e:
                        failed_urls.append({"url": base_url, "error": str(e)})
                        return self._build_bundle(base_url, start_time, records, all_discovered, selected_urls_manifest, skipped_urls, failed_urls)

                    # 3. Crawl Homepage with deadline check
                    if time.monotonic() >= total_deadline:
                        failed_urls.append({"url": norm_base, "error": "Total crawl deadline expired before homepage navigation"})
                        return self._build_bundle(base_url, start_time, records, all_discovered, selected_urls_manifest, skipped_urls, failed_urls)

                    homepage_link_evidence: list[HomepageLinkEvidence] = []
                    homepage_record, extracted_links = await self._crawl_single_page(
                        page=page,
                        target_url=norm_base,
                        page_type=PageType.HOMEPAGE,
                        base_origin=base_origin,
                        total_deadline=total_deadline,
                        homepage_link_evidence=homepage_link_evidence,
                    )
                    records.append(homepage_record)
                    selected_urls_manifest.append(norm_base)

                    # If homepage failed or was blocked, update manifest
                    if homepage_record.access_state == AccessState.BLOCKED:
                        failed_urls.append({"url": norm_base, "error": f"Access blocked: {homepage_record.access_reason}"})
                    elif homepage_record.access_state == AccessState.ERROR:
                        failed_urls.append({"url": norm_base, "error": homepage_record.error_message or homepage_record.access_reason})
                    elif homepage_record.access_state == AccessState.UNAVAILABLE:
                        failed_urls.append({"url": norm_base, "error": homepage_record.error_message or homepage_record.access_reason})

                    # Check if max_pages limit is reached (e.g. max_pages == 1)
                    if len(records) >= self.policy.max_pages:
                        return self._build_bundle(base_url, start_time, records, all_discovered, selected_urls_manifest, skipped_urls, failed_urls)

                    # 4. Discover and select pages from homepage links
                    disc_start = time.monotonic()
                    selected_pages, all_discovered, skipped = discover_and_select_pages(
                        base_url=norm_base,
                        extracted_links=extracted_links,
                        max_pages=self.policy.max_pages,
                        homepage_link_evidence=homepage_link_evidence,
                    )
                    diagnostics.discovery_duration_ms = max(0.0, (time.monotonic() - disc_start) * 1000)
                    for sk in skipped:
                        diagnostics.record_skip(sk.get("reason", "unknown"))
                    skipped_urls.extend(skipped)

                    # 5. Crawl remaining selected pages with polite delays and hard deadline
                    for target_url, page_type in selected_pages:
                        if target_url == norm_base:
                            continue

                        # Hard deadline check
                        rem_budget = total_deadline - time.monotonic()
                        if rem_budget <= 0:
                            reason = f"Total crawl deadline expired ({self.policy.max_total_duration_seconds}s limit reached)"
                            skipped_urls.append({
                                "url": target_url,
                                "reason": reason,
                            })
                            diagnostics.record_skip(reason)
                            continue

                        # Max page count check
                        if len(records) >= self.policy.max_pages:
                            reason = f"Maximum page count reached ({self.policy.max_pages})"
                            skipped_urls.append({
                                "url": target_url,
                                "reason": reason,
                            })
                            diagnostics.record_skip(reason)
                            continue

                        # Validate against policy before navigating
                        try:
                            norm_url = self.policy.enforce_navigation_policy(
                                target_url=target_url,
                                base_origin=base_origin,
                                url_guard=self.url_guard,
                                robots_policy=self.robots_policy,
                            )
                        except Exception as e:
                            skipped_urls.append({"url": target_url, "reason": str(e)})
                            diagnostics.record_skip(str(e))
                            continue

                        selected_urls_manifest.append(norm_url)

                        page_record, _ = await self._crawl_single_page(
                            page=page,
                            target_url=norm_url,
                            page_type=page_type,
                            base_origin=base_origin,
                            total_deadline=total_deadline,
                        )
                        records.append(page_record)

                        if page_record.access_state == AccessState.BLOCKED:
                            failed_urls.append({"url": norm_url, "error": f"Access blocked: {page_record.access_reason}"})
                        elif page_record.access_state == AccessState.ERROR:
                            failed_urls.append({"url": norm_url, "error": page_record.error_message or page_record.access_reason})
                        elif page_record.access_state == AccessState.UNAVAILABLE:
                            failed_urls.append({"url": norm_url, "error": page_record.error_message or page_record.access_reason})

        except TimeoutError:
            logger.warning(f"Crawl of {base_url} aborted: Total crawl deadline of {self.policy.max_total_duration_seconds}s expired.")
            failed_urls.append({"url": base_url, "error": f"Total crawl deadline of {self.policy.max_total_duration_seconds}s expired"})
        except Exception as e:
            logger.error(f"Unexpected error crawling {base_url}: {e}")
            failed_urls.append({"url": base_url, "error": str(e)})
        finally:
            blocked_count = sum(1 for r in records if r.access_state == AccessState.BLOCKED)
            failed_count = sum(
                1
                for r in records
                if r.access_state in (AccessState.ERROR, AccessState.UNAVAILABLE)
            )
            recorded_urls = {record.source_url for record in records}
            unrepresented_failures = [
                failure
                for failure in failed_urls
                if failure["url"] not in recorded_urls
            ]
            for failure in unrepresented_failures:
                diagnostics.record_failure(failure["error"])
            diagnostics.finalize(
                discovered_count=len(set(all_discovered)),
                selected_count=len(selected_urls_manifest),
                visited_count=len(records),
                blocked_count=blocked_count,
                failed_count=failed_count + len(unrepresented_failures),
            )
        logger.info(
            "Crawl completed for %s in %.2fs: %d visited (%d blocked, %d failed), %d skipped, %d retries",
            base_url,
            diagnostics.total_duration_seconds,
            diagnostics.total_visited,
            diagnostics.total_blocked,
            diagnostics.total_failed,
            diagnostics.total_skipped,
            diagnostics.total_retries,
        )

        return self._build_bundle(base_url, start_time, records, all_discovered, selected_urls_manifest, skipped_urls, failed_urls)

    def _build_bundle(
        self,
        base_url: str,
        start_time: str,
        records: list[CrawlRecord],
        discovered_urls: list[str],
        selected_urls: list[str],
        skipped_urls: list[dict[str, str]],
        failed_urls: list[dict[str, str]],
    ) -> CrawlBundle:
        """Helper to construct CrawlBundle with deterministic manifest."""
        manifest = CrawlManifest(
            base_url=base_url,
            total_discovered=len(discovered_urls),
            discovered_urls=sorted(list(set(discovered_urls))),
            selected_urls=selected_urls,
            skipped_urls=skipped_urls,
            failed_urls=failed_urls,
            crawl_start_time=start_time,
            crawl_end_time=datetime.now(timezone.utc).isoformat(),
        )
        return CrawlBundle(
            base_url=base_url,
            records=records,
            manifest=manifest,
            crawler_user_agent=self.policy.user_agent,
        )

    async def _crawl_single_page(
        self,
        page: Any,
        target_url: str,
        page_type: PageType,
        base_origin: str,
        total_deadline: float,
        homepage_link_evidence: list[HomepageLinkEvidence] | None = None,
    ) -> tuple[CrawlRecord, list[str]]:
        """Navigate to a single page with request interception, strict content-type and size validation."""
        fetch_time = datetime.now(timezone.utc).isoformat()
        page_start_mono = time.monotonic()
        nav_duration_ms = 0.0
        nav_start_mono: float | None = None
        inspection_duration_ms = 0.0
        settle_elapsed_ms = 0
        retry_number = 0
        http_status: int | None = None
        content_type: str | None = None
        html: str = ""
        visible_text: str = ""
        script_urls: list[str] = []
        extracted_links: list[str] = []
        observation = _unknown_observation()
        final_url = target_url
        nav_completed = False
        redirect_chain: list[str] = [target_url]
        response_headers: dict[str, str] = {}
        error_msg: str | None = None

        rem_time = total_deadline - time.monotonic()
        if rem_time <= 0:
            error_msg = "Total crawl deadline expired before page navigation"
            record = CrawlRecord(
                canonical_url=normalize_url(target_url),
                source_url=target_url,
                page_type=page_type,
                http_status=None,
                content_type=None,
                access_state=AccessState.UNAVAILABLE,
                fetch_timestamp=fetch_time,
                access_reason=error_msg,
                error_message=error_msg,
                observation_metadata=_unknown_observation({"deadline_timeout": True}),
            )
            return record, []

        redirect_count = 0

        # Request event listener to record genuine redirects in order
        def on_request(req: Any) -> None:
            if req.is_navigation_request() and req.redirected_from is not None:
                if req.url not in redirect_chain:
                    redirect_chain.append(req.url)

        # Request interception handler: inspects EVERY outbound request
        async def handle_navigation_route(route: Any) -> None:
            nonlocal redirect_count
            req = route.request
            req_url = req.url

            # 1. SSRF Guard on ALL outbound requests (main-frame, subresources, scripts, images, etc.)
            try:
                self.policy.validate_ssrf(req_url, self.url_guard)
            except Exception as ex:
                logger.warning(f"SSRF guard aborted request to {req_url}: {ex}")
                await route.abort("blockedbyclient")
                return
            if not await self._origin_pacer.wait(
                get_origin(req_url), total_deadline
            ):
                await route.abort("timedout")
                return

            # 2. Main-frame navigation requests only:
            if req.is_navigation_request():
                # Track genuine redirects using request.redirected_from
                if req.redirected_from is not None:
                    redirect_count += 1
                    if redirect_count > self.policy.max_redirects:
                        logger.warning(f"Navigation redirect limit ({self.policy.max_redirects}) exceeded for {req_url}")
                        await route.abort("blockedbyclient")
                        return
                # Enforce same-origin and robots.txt on main-frame document navigations
                try:
                    self.policy.enforce_navigation_policy(
                        target_url=req_url,
                        base_origin=base_origin,
                        url_guard=self.url_guard,
                        robots_policy=self.robots_policy,
                    )
                except Exception as ex:
                    logger.warning(f"Main-frame navigation to {req_url} rejected: {ex}")
                    await route.abort("blockedbyclient")
                    return

            await route.fallback()

        try:
            page.on("request", on_request)
            await page.route("**/*", handle_navigation_route)
            retry_number = 0
            response = None
            origin = get_origin(target_url)
            nav_start_mono = time.monotonic()
            while True:
                remaining = total_deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        "Total crawl deadline expired before page navigation"
                    )
                response = await page.goto(
                    target_url,
                    timeout=int(min(self.policy.page_timeout_seconds, remaining) * 1000),
                    wait_until="domcontentloaded",
                )
                if response is not None:
                    _enforce_declared_response_size(
                        response.headers,
                        self.policy.max_response_size_bytes,
                    )
                if response is None or response.status not in RETRYABLE_HTTP_STATUSES:
                    break

                server_retry_delay = parse_retry_after(
                    response.headers.get("retry-after")
                )
                retry_delay = (
                    server_retry_delay
                    if server_retry_delay is not None
                    else self._retry_delay(retry_number + 1)
                )

                # Never retry a challenge or explicit access-denied page, even if its
                # HTTP status would otherwise be considered transient.
                try:
                    challenge_state = classify_access_state(
                        http_status=None,
                        rendered_html=await page.content(),
                        visible_text=await page.inner_text("body"),
                        final_url=page.url,
                    )[0]
                except Exception as ex:
                    logger.warning(
                        "Could not inspect transient response from %s; not retrying: %s",
                        target_url,
                        ex,
                    )
                    break
                if challenge_state == AccessState.BLOCKED:
                    break

                if retry_number >= self.policy.max_retries:
                    break
                if (
                    server_retry_delay is not None
                    and retry_delay > self.policy.max_retry_delay_seconds
                ):
                    logger.info(
                        "Skipping retry for %s because Retry-After (%.3fs) exceeds "
                        "the permitted retry delay (%.3fs)",
                        target_url,
                        retry_delay,
                        self.policy.max_retry_delay_seconds,
                    )
                    break
                if retry_delay >= total_deadline - time.monotonic():
                    break

                retry_number += 1
                self._origin_pacer.pause(origin, retry_delay)
                logger.info(
                    "Retrying %s after HTTP %s (retry %d/%d, delay %.3fs)",
                    target_url,
                    response.status,
                    retry_number,
                    self.policy.max_retries,
                    retry_delay,
                )

            nav_duration_ms = max(0.0, (time.monotonic() - nav_start_mono) * 1000)

            final_url = page.url
            nav_completed = True

            if response:
                http_status = response.status
                headers = response.headers
                content_type = headers.get("content-type")
                response_headers = {k: v for k, v in list(headers.items())[:20]}

                # Strict Media-Type validation
                is_valid_type, parsed_type = parse_and_validate_media_type(content_type)
                if not is_valid_type and (http_status is None or http_status < 400):
                    raise UnsupportedContentTypeError(
                        f"Unsupported content-type '{content_type}' (media type: '{parsed_type}'). "
                        "Only 'text/html' and 'application/xhtml+xml' page responses permitted."
                    )

            if http_status not in DIRECT_BLOCK_HTTP_STATUSES:
                readiness_started = time.monotonic()
                settle_budget = total_deadline - readiness_started
                if settle_budget <= 0:
                    raise TimeoutError("Total crawl deadline expired before rendered-page settling")
                settle_seconds = min(self.policy.post_load_settle_seconds, settle_budget)
                if settle_seconds:
                    await asyncio.sleep(settle_seconds)
                if total_deadline - time.monotonic() <= 0:
                    raise TimeoutError("Total crawl deadline expired during rendered-page settling")
                settle_elapsed_ms = round((time.monotonic() - readiness_started) * 1000)
                logger.debug(
                    "Rendered-page readiness for %s: DOMContentLoaded plus %d ms settling wait",
                    target_url,
                    settle_elapsed_ms,
                )

            # Grab content
            html = await page.content()
            rendered_size_bytes = len(html.encode("utf-8"))
            if rendered_size_bytes > self.policy.max_response_size_bytes:
                raise ResourceLimitExceededError(
                    f"Rendered HTML size ({rendered_size_bytes} bytes) exceeded "
                    f"maximum ({self.policy.max_response_size_bytes} bytes)"
                )
            visible_text = await page.inner_text("body")

            access_state, access_reason = classify_access_state(
                http_status=http_status,
                rendered_html=html,
                visible_text=visible_text,
                final_url=final_url,
            )

            if access_state == AccessState.ACCESSIBLE:
                # Check remaining budget before DOM inspection
                inspection_rem = total_deadline - time.monotonic()
                if inspection_rem <= 0:
                    raise TimeoutError("Total crawl deadline expired before DOM inspection")

                # Extract outgoing links
                link_elements = await page.query_selector_all("a[href]")
                for link in link_elements:
                    try:
                        href = await link.get_attribute("href")
                        if href:
                            extracted_links.append(href)
                    except Exception:
                        continue

                    if homepage_link_evidence is not None:
                        try:
                            context = await link.evaluate(
                                """anchor => {
                                    const navigation = anchor.closest(
                                        'nav, [role="navigation"]'
                                    );
                                    const footerElement = Boolean(
                                        anchor.closest('footer, [role="contentinfo"]')
                                    );
                                    const navigationDescription = navigation
                                        ? [
                                            navigation.getAttribute("aria-label") || "",
                                            navigation.getAttribute("title") || "",
                                            navigation.id || "",
                                            typeof navigation.className === "string"
                                                ? navigation.className
                                                : ""
                                        ].join(" ")
                                        : "";
                                    const footer = footerElement ||
                                        /\\bfooter\\b/i.test(navigationDescription);
                                    return {
                                        anchorText: (
                                            anchor.innerText ||
                                            anchor.getAttribute("aria-label") ||
                                            anchor.getAttribute("title") ||
                                            ""
                                        ).trim(),
                                        inPrimaryNavigation: !footer &&
                                            Boolean(navigation) &&
                                            (
                                                Boolean(anchor.closest("header")) ||
                                                /\\b(primary|main|global|site)\\b/i.test(
                                                    navigationDescription
                                                )
                                            ),
                                        inCategoryNavigation: !footer &&
                                            Boolean(navigation) &&
                                            /\\b(categor(?:y|ies)|collections?|shop|products?)\\b/i
                                                .test(navigationDescription),
                                        inFooter: footer
                                    };
                                }"""
                            )
                            homepage_link_evidence.append(
                                HomepageLinkEvidence(
                                    href=href,
                                    anchor_text=context["anchorText"],
                                    in_primary_navigation=context[
                                        "inPrimaryNavigation"
                                    ],
                                    in_category_navigation=context[
                                        "inCategoryNavigation"
                                    ],
                                    in_footer=context["inFooter"],
                                )
                            )
                        except Exception as exc:
                            logger.debug(
                                "Could not capture homepage link evidence: %s",
                                exc,
                            )

                # Dynamic DOM inspection wrapped with remaining time check
                insp_start_mono = time.monotonic()
                try:
                    async with asyncio.timeout(inspection_rem):
                        observation, script_urls = await inspect_page_dom(
                            page=page,
                            max_scroll_attempts=self.policy.max_scroll_attempts,
                        )
                finally:
                    inspection_duration_ms = max(
                        0.0, (time.monotonic() - insp_start_mono) * 1000
                    )
                observation = replace(
                    observation,
                    extra_signals={
                        **observation.extra_signals,
                        "page_readiness": {
                            "strategy": "domcontentloaded_bounded_settle",
                            "settle_wait_ms": settle_elapsed_ms,
                        },
                    },
                )
            else:
                # Never convert blocked, unavailable, or error pages into NOT_OBSERVED
                observation = _unknown_observation(
                    {
                        "inspection_skipped": True,
                        "access_state": access_state.value,
                    }
                )

        except TimeoutError:
            error_msg = "Total crawl deadline expired during page operation or inspection"
            logger.warning(f"{error_msg} for {target_url}")
            access_state = AccessState.UNAVAILABLE
            access_reason = error_msg
            observation = _unknown_observation({"deadline_timeout": True})
        except Exception as e:
            error_msg = str(e)
            logger.warning(f"Error crawling {target_url}: {e}")
            if isinstance(e, ResourceLimitExceededError):
                error_msg = f"Response size limit exceeded: {e}"
                html = ""
                visible_text = ""
                access_state = AccessState.ERROR
                access_reason = error_msg
            else:
                access_state, access_reason = classify_access_state(
                    http_status=http_status,
                    rendered_html=html,
                    visible_text=visible_text,
                    final_url=final_url,
                    error=e,
                )
            # If inspection failed due to error, metadata is marked unknown
            observation = _unknown_observation({"crawl_error": str(e)})
        finally:
            if nav_start_mono is not None and not nav_completed:
                nav_duration_ms = max(
                    0.0, (time.monotonic() - nav_start_mono) * 1000
                )
            try:
                page.remove_listener("request", on_request)
            except Exception:
                pass
            try:
                await page.unroute("**/*", handle_navigation_route)
            except Exception:
                pass
            if (
                not nav_completed
                and hasattr(page, "is_closed")
                and not page.is_closed()
                and total_deadline - time.monotonic() > 0.05
            ):
                try:
                    reset_timeout_ms = int(min(2.0, total_deadline - time.monotonic()) * 1000)
                    await page.goto(
                        "about:blank",
                        wait_until="domcontentloaded",
                        timeout=max(100, reset_timeout_ms),
                    )
                except Exception:
                    pass

        record = CrawlRecord(
            canonical_url=normalize_url(final_url),
            source_url=target_url,
            page_type=page_type,
            http_status=http_status,
            content_type=content_type,
            access_state=access_state,
            fetch_timestamp=fetch_time,
            rendered_html=html,
            visible_text=visible_text,
            script_urls=script_urls,
            access_reason=access_reason,
            error_message=error_msg,
            observation_metadata=observation,
            provisional_redirect_chain=redirect_chain,
            provisional_response_headers=response_headers,
        )

        total_page_duration_ms = max(0.0, (time.monotonic() - page_start_mono) * 1000)
        if self.last_diagnostics is not None:
            self.last_diagnostics.record_page_timing(
                PageTiming(
                    url=target_url,
                    page_type=page_type.value,
                    navigation_duration_ms=nav_duration_ms,
                    settle_duration_ms=float(settle_elapsed_ms),
                    inspection_duration_ms=inspection_duration_ms,
                    total_duration_ms=total_page_duration_ms,
                    retries_count=retry_number,
                    http_status=http_status,
                    access_state=access_state.value,
                    access_reason=access_reason,
                    error_message=error_msg,
                )
            )

        return record, extracted_links
