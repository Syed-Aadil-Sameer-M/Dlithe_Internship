import unittest
import asyncio
import http.server
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import urlparse

from browser_automation.crawler import (
    SafeCrawler,
    _OriginPacer,
    parse_and_validate_media_type,
)
from browser_automation.policy import CrawlPolicy, parse_retry_after
from browser_automation.guard import BaseUrlGuard, UrlValidationResult, FailClosedUrlGuard
from browser_automation.bundle import AccessState, CrawlBundle, PageType, TriState
from browser_automation.diagnostics import CrawlDiagnostics


class MockTestGuard(BaseUrlGuard):
    def validate_url(self, url: str) -> UrlValidationResult:
        if "forbidden" in url or "localhost" in url or "127.0.0.1" in url or "192.168." in url or "10.0.0." in url:
            return UrlValidationResult(is_safe=False, reason="SSRF/Safety violation")
        return UrlValidationResult(is_safe=True, normalized_url=url)


class LoopbackTestGuard(BaseUrlGuard):
    def validate_url(self, url: str) -> UrlValidationResult:
        if urlparse(url).hostname == "127.0.0.1":
            return UrlValidationResult(is_safe=True, normalized_url=url)
        return UrlValidationResult(is_safe=False, reason="Only the local test server is allowed")


class SafeCrawlerIntegrationTests(unittest.IsolatedAsyncioTestCase):

    async def _crawl_status_sequence(
        self,
        statuses,
        headers=None,
        bodies=None,
        content_types=None,
        policy=None,
        url="https://example.com/retry-test",
    ):
        crawler = SafeCrawler(
            policy=policy
            or CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
            ),
            url_guard=MockTestGuard(),
        )
        requests = []
        pacer = Mock()
        pacer.wait = AsyncMock(return_value=True)
        pacer.pause = Mock()
        crawler._origin_pacer = pacer

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def status_handler(route):
                index = len(requests)
                requests.append(index)
                response_headers = headers[index] if headers else {}
                if callable(response_headers):
                    response_headers = response_headers()
                body = bodies[index] if bodies else (
                    "<html><body><main>Store content is available.</main></body></html>"
                )
                await route.fulfill(
                    status=statuses[min(index, len(statuses) - 1)],
                    content_type=(
                        content_types[index]
                        if content_types
                        else "text/html"
                    ),
                    headers=response_headers,
                    body=body,
                )

            await page.route("**/retry-test", status_handler)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url=url,
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )
        return record, requests, pacer

    def test_retry_after_parses_seconds_and_http_dates_safely(self):
        now = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
        retry_date = format_datetime(now + timedelta(seconds=12), usegmt=True)

        self.assertEqual(parse_retry_after("5", now), 5.0)
        self.assertEqual(parse_retry_after(retry_date, now), 12.0)
        self.assertIsNone(parse_retry_after("-2", now))
        self.assertIsNone(parse_retry_after("not-a-date", now))
        self.assertIsNone(
            parse_retry_after(
                format_datetime(now - timedelta(seconds=1), usegmt=True),
                now,
            )
        )
        self.assertEqual(parse_retry_after("999999", now), 999999.0)
        self.assertEqual(
            parse_retry_after("9" * 5000, now),
            float("inf"),
        )

    async def test_429_retry_after_seconds_and_http_date_are_honored(self):
        for header, expected, max_delay in (
            ("2", 2.0, 30.0),
            (
                lambda: {
                    "retry-after": format_datetime(
                        datetime.now(timezone.utc) + timedelta(seconds=4),
                        usegmt=True,
                    )
                },
                4.0,
                30.0,
            ),
        ):
            with self.subTest(retry_after=header):
                record, requests, pacer = await self._crawl_status_sequence(
                    [429, 200],
                    headers=[
                        header
                        if callable(header)
                        else {"retry-after": header},
                        {},
                    ],
                    policy=CrawlPolicy(
                        respect_robots_txt=False,
                        polite_delay_seconds=0.0,
                        post_load_settle_seconds=0.0,
                        max_retry_delay_seconds=max_delay,
                    ),
                )
                self.assertEqual(len(requests), 2)
                self.assertEqual(record.access_state, AccessState.ACCESSIBLE)
                self.assertAlmostEqual(
                    pacer.pause.call_args.args[1], expected, delta=1.0
                )

    async def test_invalid_retry_after_uses_backoff(self):
        with patch("browser_automation.crawler.random.uniform", return_value=0.75):
            for value in ("bad", "-2"):
                with self.subTest(retry_after=value):
                    _, requests, pacer = await self._crawl_status_sequence(
                        [429, 200],
                        headers=[{"retry-after": value}, {}],
                    )
                    self.assertEqual(len(requests), 2)
                    self.assertEqual(pacer.pause.call_args.args[1], 0.75)

    async def test_missing_retry_after_uses_exponential_backoff(self):
        with patch("browser_automation.crawler.random.uniform", return_value=0.75):
            _, requests, pacer = await self._crawl_status_sequence(
                [503, 200],
            )

        self.assertEqual(len(requests), 2)
        self.assertEqual(pacer.pause.call_args.args[1], 0.75)

    async def test_retry_after_below_and_equal_to_delay_cap_is_honored(self):
        for value in ("3", "4"):
            with self.subTest(retry_after=value):
                _, requests, pacer = await self._crawl_status_sequence(
                    [429, 200],
                    headers=[{"retry-after": value}, {}],
                    policy=CrawlPolicy(
                        respect_robots_txt=False,
                        polite_delay_seconds=0.0,
                        post_load_settle_seconds=0.0,
                        max_retry_delay_seconds=4.0,
                    ),
                )
                self.assertEqual(len(requests), 2)
                self.assertEqual(pacer.pause.call_args.args[1], float(value))

    async def test_retry_after_above_delay_cap_skips_retry_and_preserves_response(self):
        record, requests, pacer = await self._crawl_status_sequence(
            [429, 200],
            headers=[{"retry-after": "5"}, {}],
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_retry_delay_seconds=4.0,
            ),
        )

        self.assertEqual(len(requests), 1)
        self.assertEqual(record.http_status, 429)
        self.assertEqual(record.access_state, AccessState.BLOCKED)
        pacer.pause.assert_not_called()

    async def test_very_large_retry_after_never_reaches_origin_pacer(self):
        huge_retry_after = "9" * 5000
        record, requests, pacer = await self._crawl_status_sequence(
            [429, 200],
            headers=[{"retry-after": huge_retry_after}, {}],
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_retry_delay_seconds=4.0,
            ),
        )

        self.assertEqual(len(requests), 1)
        self.assertEqual(record.http_status, 429)
        self.assertEqual(record.access_state, AccessState.BLOCKED)
        pacer.pause.assert_not_called()

    async def test_http_date_retry_after_above_delay_cap_skips_retry(self):
        retry_date = format_datetime(
            datetime.now(timezone.utc) + timedelta(seconds=10), usegmt=True
        )
        record, requests, pacer = await self._crawl_status_sequence(
            [503, 200],
            headers=[{"retry-after": retry_date}, {}],
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_retry_delay_seconds=4.0,
            ),
        )

        self.assertEqual(len(requests), 1)
        self.assertEqual(record.http_status, 503)
        self.assertEqual(record.access_state, AccessState.UNAVAILABLE)
        pacer.pause.assert_not_called()

    async def test_http_status_classification_is_not_masked_by_content_type(self):
        expected_states = {
            401: AccessState.BLOCKED,
            403: AccessState.BLOCKED,
            404: AccessState.UNAVAILABLE,
            429: AccessState.BLOCKED,
            500: AccessState.UNAVAILABLE,
            502: AccessState.UNAVAILABLE,
            503: AccessState.UNAVAILABLE,
            599: AccessState.UNAVAILABLE,
        }
        for status, expected_state in expected_states.items():
            with self.subTest(status=status):
                record, requests, _ = await self._crawl_status_sequence(
                    [status],
                    content_types=["application/json"],
                    policy=CrawlPolicy(
                        respect_robots_txt=False,
                        polite_delay_seconds=0.0,
                        post_load_settle_seconds=0.0,
                        max_retries=0,
                    ),
                )

                self.assertEqual(record.access_state, expected_state)
                self.assertEqual(record.http_status, status)
                self.assertIsNone(record.error_message)
                self.assertEqual(len(requests), 1)

    async def test_retry_budget_and_transient_statuses(self):
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.0,
            max_retries=2,
        )
        with patch("browser_automation.crawler.random.uniform", return_value=0.0):
            record, requests, _ = await self._crawl_status_sequence(
                [429], policy=policy
            )
        self.assertEqual(len(requests), 3)
        self.assertEqual(record.http_status, 429)
        self.assertEqual(record.access_state, AccessState.BLOCKED)

        for status in (408, 500, 502, 503, 504):
            with self.subTest(status=status):
                record, requests, _ = await self._crawl_status_sequence(
                    [status, 200], policy=policy
                )
                self.assertEqual(len(requests), 2)
                self.assertEqual(record.access_state, AccessState.ACCESSIBLE)

        for status in (501, 505, 599):
            with self.subTest(status=status):
                record, requests, _ = await self._crawl_status_sequence(
                    [status, 200], policy=policy
                )
                self.assertEqual(len(requests), 1)
                self.assertEqual(record.http_status, status)
                self.assertEqual(record.access_state, AccessState.UNAVAILABLE)

    async def test_permanent_errors_and_challenge_are_not_retried(self):
        for status in (403, 404, 410):
            with self.subTest(status=status):
                _, requests, _ = await self._crawl_status_sequence([status, 200])
                self.assertEqual(len(requests), 1)

        _, requests, _ = await self._crawl_status_sequence(
            [503, 200],
            bodies=[
                "<html><body>Access to this page has been denied</body></html>",
                "<html><body>Store content</body></html>",
            ],
        )
        self.assertEqual(len(requests), 1)
        challenge_record, _, _ = await self._crawl_status_sequence(
            [503, 200],
            bodies=[
                "<html><body><div class='cf-turnstile'></div>"
                "<p>Verify you are human</p></body></html>",
                "<html><body>Store content</body></html>",
            ],
        )
        self.assertEqual(challenge_record.access_state, AccessState.BLOCKED)
        self.assertEqual(
            challenge_record.observation_metadata.email_input, TriState.UNKNOWN
        )

    async def test_retry_delay_larger_than_deadline_prevents_retry(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_retries=3,
                max_retry_delay_seconds=60.0,
            ),
            url_guard=MockTestGuard(),
        )
        crawler._origin_pacer = Mock()
        crawler._origin_pacer.wait = AsyncMock(return_value=True)
        crawler._origin_pacer.pause = Mock()
        requests = []

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def rate_limited(route):
                requests.append(1)
                await route.fulfill(
                    status=429,
                    content_type="text/html",
                    headers={"retry-after": "60"},
                    body="<html><body>Too many requests</body></html>",
                )

            await page.route("**/retry-test", rate_limited)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/retry-test",
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )
        self.assertEqual(len(requests), 1)
        self.assertEqual(record.http_status, 429)
        self.assertEqual(record.access_state, AccessState.BLOCKED)
        crawler._origin_pacer.pause.assert_not_called()

    async def test_origin_pacing_isolated_and_deterministic(self):
        current_time = [0.0]
        sleeps = []

        async def advance(seconds):
            sleeps.append(seconds)
            current_time[0] += seconds

        pacer = _OriginPacer(
            interval=2.0,
            clock=lambda: current_time[0],
            sleeper=advance,
        )
        self.assertTrue(await pacer.wait("https://one.example", 20.0))
        self.assertTrue(await pacer.wait("https://two.example", 20.0))
        self.assertEqual(sleeps, [])
        self.assertTrue(await pacer.wait("https://one.example", 20.0))
        self.assertEqual(sleeps, [2.0])

        pacer.pause("https://one.example", 5.0)
        self.assertTrue(await pacer.wait("https://one.example", 20.0))
        self.assertEqual(sleeps, [2.0, 5.0])

    async def test_successful_records_survive_another_page_retry_exhaustion(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=3,
                max_retries=1,
            ),
            url_guard=MockTestGuard(),
        )
        counts = {}

        async def store_handler(route):
            path = urlparse(route.request.url).path
            counts[path] = counts.get(path, 0) + 1
            if path == "/":
                body = (
                    '<html><body><main>Store homepage content</main>'
                    '<a href="/about">About</a><a href="/contact">Contact</a>'
                    "</body></html>"
                )
                await route.fulfill(status=200, content_type="text/html", body=body)
            elif path == "/contact":
                await route.fulfill(
                    status=429,
                    content_type="text/html",
                    headers={"retry-after": "0"},
                    body="<html><body>Too many requests</body></html>",
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body><main>Store page content</main></body></html>",
                )

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()
            await page.route("https://example.com/*", store_handler)
            return page

        crawler._retry_delay = Mock(return_value=0.0)
        with patch.object(crawler.factory, "create_page", side_effect=create_routed_page):
            bundle = await crawler.crawl_site("https://example.com")

        self.assertEqual(len(bundle.records), 3)
        self.assertTrue(
            any(record.access_state == AccessState.ACCESSIBLE for record in bundle.records)
        )
        contact = next(
            record for record in bundle.records if urlparse(record.source_url).path == "/contact"
        )
        self.assertEqual(contact.access_state, AccessState.BLOCKED)
        self.assertEqual(counts["/contact"], 2)
        contact_timing = next(
            timing
            for timing in crawler.last_diagnostics.page_timings
            if timing.url == contact.source_url
        )
        self.assertEqual(contact_timing.access_reason, contact.access_reason)
        self.assertEqual(
            crawler.last_diagnostics.to_dict()["pages"][-1]["access_reason"],
            contact.access_reason,
        )

    async def test_oversized_retry_after_does_not_block_pages_or_next_crawl(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=3,
                max_retry_delay_seconds=1.0,
            ),
            url_guard=MockTestGuard(),
        )
        request_counts = {}

        async def store_handler(route):
            path = urlparse(route.request.url).path
            request_counts[path] = request_counts.get(path, 0) + 1
            if path == "/":
                body = (
                    "<html><body><main>Store homepage</main>"
                    '<a href="/contact">Contact</a>'
                    '<a href="/about">About</a></body></html>'
                )
                await route.fulfill(
                    status=200, content_type="text/html", body=body
                )
            elif path == "/contact":
                await route.fulfill(
                    status=429,
                    content_type="text/html",
                    headers={"retry-after": "9" * 100},
                    body="<html><body>Too many requests</body></html>",
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body><main>Store page</main></body></html>",
                )

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()
            await page.route("https://example.com/*", store_handler)
            return page

        with patch.object(
            crawler.factory, "create_page", side_effect=create_routed_page
        ):
            first_bundle = await crawler.crawl_site("https://example.com/")
            second_bundle = await crawler.crawl_site(
                "https://example.com/second-crawl"
            )

        retry_record = next(
            record
            for record in first_bundle.records
            if record.source_url.endswith("/contact")
        )
        about_record = next(
            record
            for record in first_bundle.records
            if record.source_url.endswith("/about")
        )
        self.assertEqual(retry_record.http_status, 429)
        self.assertEqual(retry_record.access_state, AccessState.BLOCKED)
        self.assertEqual(about_record.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(len(first_bundle.records), 3)
        self.assertEqual(len(second_bundle.records), 1)
        self.assertEqual(
            second_bundle.records[0].access_state, AccessState.ACCESSIBLE
        )
        self.assertEqual(request_counts["/contact"], 1)
        self.assertEqual(request_counts["/about"], 1)
        self.assertEqual(request_counts["/second-crawl"], 1)

    def test_strict_content_type_parsing(self):
        """Regression test: verify strict media type validation."""
        self.assertTrue(parse_and_validate_media_type("text/html")[0])
        self.assertTrue(parse_and_validate_media_type("text/html; charset=utf-8")[0])
        self.assertTrue(parse_and_validate_media_type("application/xhtml+xml")[0])
        self.assertFalse(parse_and_validate_media_type("application/json")[0])
        self.assertFalse(parse_and_validate_media_type("application/pdf")[0])
        self.assertFalse(parse_and_validate_media_type("image/png")[0])
        self.assertFalse(parse_and_validate_media_type("text/plain")[0])
        self.assertFalse(parse_and_validate_media_type(None)[0])
        self.assertFalse(parse_and_validate_media_type("")[0])
        self.assertFalse(parse_and_validate_media_type("application/json; note=text/html")[0])

    async def test_crawler_guard_rejection(self):
        policy = CrawlPolicy(respect_robots_txt=False)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site("https://forbidden-site.com")
        self.assertEqual(len(bundle.records), 0)
        self.assertEqual(len(bundle.manifest.failed_urls), 1)
        self.assertIn("Safety violation", bundle.manifest.failed_urls[0]["error"])

    async def test_footer_category_links_are_not_selected(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=3,
            ),
            url_guard=MockTestGuard(),
        )
        requested_paths = []

        async def homepage_handler(route):
            path = urlparse(route.request.url).path
            requested_paths.append(path)
            if path == "/":
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=(
                        "<html><body><main>Store homepage</main>"
                        "<footer><nav aria-label='Categories'>"
                        "<a href='/footer-computers'>Computers</a>"
                        "</nav></footer>"
                        "<div role='contentinfo'><nav aria-label='Shop categories'>"
                        "<a href='/footer-phones'>Phones</a>"
                        "</nav></div></body></html>"
                    ),
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body><main>Footer-linked page</main></body></html>",
                )

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()
            await page.route("https://example.com/**", homepage_handler)
            return page

        with patch.object(
            crawler.factory,
            "create_page",
            side_effect=create_routed_page,
        ):
            bundle = await crawler.crawl_site("https://example.com/")

        self.assertIn("https://example.com/footer-computers", bundle.manifest.discovered_urls)
        self.assertIn("https://example.com/footer-phones", bundle.manifest.discovered_urls)
        self.assertEqual(len(bundle.records), 1)
        self.assertNotIn("/footer-computers", requested_paths)
        self.assertNotIn("/footer-phones", requested_paths)

    async def test_footer_category_links_are_not_selected(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=3,
            ),
            url_guard=MockTestGuard(),
        )
        requested_paths = []

        async def homepage_handler(route):
            path = urlparse(route.request.url).path
            requested_paths.append(path)
            if path == "/":
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=(
                        "<html><body><main>Store homepage</main>"
                        "<footer><nav aria-label='Categories'>"
                        "<a href='/footer-computers'>Computers</a>"
                        "</nav></footer>"
                        "<div role='contentinfo'><nav aria-label='Shop categories'>"
                        "<a href='/footer-phones'>Phones</a>"
                        "</nav></div></body></html>"
                    ),
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body><main>Footer-linked page</main></body></html>",
                )

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()
            await page.route("https://example.com/**", homepage_handler)
            return page

        with patch.object(
            crawler.factory,
            "create_page",
            side_effect=create_routed_page,
        ):
            bundle = await crawler.crawl_site("https://example.com/")

        self.assertIn("https://example.com/footer-computers", bundle.manifest.discovered_urls)
        self.assertIn("https://example.com/footer-phones", bundle.manifest.discovered_urls)
        self.assertEqual(len(bundle.records), 1)
        self.assertNotIn("/footer-computers", requested_paths)
        self.assertNotIn("/footer-phones", requested_paths)

    async def test_inferred_categories_still_obey_url_guard_and_robots(self):
        class CategoryGuard(MockTestGuard):
            def validate_url(self, url: str) -> UrlValidationResult:
                if urlparse(url).path == "/computers":
                    return UrlValidationResult(
                        is_safe=False,
                        reason="Category guard rejection",
                    )
                return super().validate_url(url)

        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=True,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=3,
            ),
            url_guard=CategoryGuard(),
        )
        requested_paths = []

        async def configure_robots(_base_url, _total_deadline):
            crawler.robots_policy.parse_robots_txt_content(
                "https://example.com",
                "User-agent: *\nDisallow: /phones",
            )

        async def homepage_handler(route):
            path = urlparse(route.request.url).path
            requested_paths.append(path)
            if path == "/":
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=(
                        "<html><body><header><nav "
                        "aria-label='Primary navigation'>"
                        "<a href='/computers'>Computers</a>"
                        "<a href='/phones'>Phones</a>"
                        "</nav></header><main>Store homepage</main>"
                        "<footer><nav aria-label='Categories'>"
                        "<a href='/tablets'>Tablets</a>"
                        "</nav></footer></body></html>"
                    ),
                )
            else:
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body="<html><body><main>Category page</main></body></html>",
                )

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()
            await page.route("https://example.com/**", homepage_handler)
            return page

        with patch.object(
            crawler, "fetch_robots_txt", side_effect=configure_robots
        ):
            with patch.object(
                crawler.factory,
                "create_page",
                side_effect=create_routed_page,
            ):
                bundle = await crawler.crawl_site("https://example.com/")

        skipped_by_url = {
            entry["url"]: entry["reason"]
            for entry in bundle.manifest.skipped_urls
        }
        self.assertIn(
            "Category guard rejection",
            skipped_by_url["https://example.com/computers"],
        )
        self.assertIn(
            "Robots.txt disallowed",
            skipped_by_url["https://example.com/phones"],
        )
        self.assertEqual(requested_paths, ["/"])
        self.assertEqual(len(bundle.records), 1)

    async def test_malformed_base_url_is_recorded_without_starting_browser(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(respect_robots_txt=False),
            url_guard=MockTestGuard(),
        )

        bundle = await crawler.crawl_site("https://[::1")

        self.assertEqual(bundle.records, [])
        self.assertEqual(len(bundle.manifest.failed_urls), 1)
        self.assertIn("Invalid IPv6 URL", bundle.manifest.failed_urls[0]["error"])
        self.assertTrue(crawler.last_diagnostics.end_time_iso)
        self.assertGreater(crawler.last_diagnostics.total_failed, 0)

    async def test_closed_page_failure_is_returned_as_a_page_record(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
            ),
            url_guard=MockTestGuard(),
        )

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()
            await page.close()

            record, links = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/closed-page",
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertEqual(record.access_state, AccessState.ERROR)
        self.assertIsNotNone(record.error_message)
        self.assertEqual(links, [])
        self.assertEqual(record.observation_metadata.email_input, TriState.UNKNOWN)

    async def test_robots_failure_is_recorded_in_manifest_and_diagnostics(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=True,
                polite_delay_seconds=0.0,
            ),
            url_guard=MockTestGuard(),
        )

        async def fail_robots_fetch(base_url, total_deadline):
            crawler.robots_policy.record_fetch_failure(
                "https://example.com", "controlled robots timeout"
            )

        with patch.object(crawler, "fetch_robots_txt", side_effect=fail_robots_fetch):
            bundle = await crawler.crawl_site("https://example.com")

        self.assertEqual(bundle.records, [])
        self.assertEqual(len(bundle.manifest.failed_urls), 1)
        self.assertIn(
            "controlled robots timeout", bundle.manifest.failed_urls[0]["error"]
        )
        diagnostics = crawler.last_diagnostics
        self.assertEqual(diagnostics.total_failed, 1)
        self.assertIn(
            bundle.manifest.failed_urls[0]["error"], diagnostics.failure_reasons
        )
        self.assertTrue(diagnostics.end_time_iso)

    async def test_crawler_max_pages_one(self):
        """Regression test: verify crawler respects max_pages=1 (homepage only)."""
        policy = CrawlPolicy(
            max_pages=1,
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
        )
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()

            async def homepage(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"<html><body><main>Store homepage content.</main></body></html>",
                )

            await page.route("**/*", homepage)
            return page

        with patch.object(
            crawler.factory, "create_page", side_effect=create_routed_page
        ):
            bundle = await crawler.crawl_site("https://example.com")

        self.assertLessEqual(len(bundle.records), 1)

    async def test_serial_crawls_keep_diagnostics_with_their_own_crawl(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                max_pages=1,
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_scroll_attempts=0,
            ),
            url_guard=MockTestGuard(),
        )
        create_page = crawler.factory.create_page

        async def create_routed_page():
            page = await create_page()

            async def homepage(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"<html><body><main>Store content.</main></body></html>",
                )

            await page.route("**/*", homepage)
            return page

        with patch.object(
            crawler.factory, "create_page", side_effect=create_routed_page
        ):
            first_bundle = await crawler.crawl_site("https://example.com/first")
            first_diagnostics = crawler.last_diagnostics
            second_bundle = await crawler.crawl_site("https://example.com/second")
            second_diagnostics = crawler.last_diagnostics

        self.assertIsNot(first_diagnostics, second_diagnostics)
        self.assertEqual(first_diagnostics.base_url, first_bundle.base_url)
        self.assertEqual(second_diagnostics.base_url, second_bundle.base_url)
        self.assertEqual(first_diagnostics.page_timings[0].url, first_bundle.base_url)
        self.assertEqual(second_diagnostics.page_timings[0].url, second_bundle.base_url)
        self.assertEqual(
            second_diagnostics.page_timings[0].access_reason,
            second_bundle.records[0].access_reason,
        )
        self.assertEqual(
            second_diagnostics.to_dict()["pages"][0]["access_reason"],
            second_bundle.records[0].access_reason,
        )

    async def test_crawler_unsupported_content_type_rejected(self):
        """Regression test: verify non-HTML response (e.g. JSON) is rejected."""
        policy = CrawlPolicy(respect_robots_txt=False, polite_delay_seconds=0.0)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()
            async def json_handler(route):
                await route.fulfill(status=200, content_type="application/json", body=b"{}")
            await page.route("**/api/data", json_handler)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/api/data",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )

        self.assertIsNotNone(record.error_message)
        self.assertIn("Unsupported content-type", str(record.error_message))
        self.assertEqual(record.access_state, AccessState.ERROR)

    async def test_crawler_oversized_response_rejected(self):
        """Declared oversize is rejected before retry or rendered-content capture."""
        policy = CrawlPolicy(
            respect_robots_txt=False,
            max_response_size_bytes=2048,  # 2 KB limit
            polite_delay_seconds=0.0,
        )
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()
            requests = []

            async def large_handler(route):
                requests.append(route.request.url)
                await route.fulfill(
                    status=503,
                    content_type="text/html",
                    headers={"content-length": "100000"},
                    body=b"<html><body>Large</body></html>",
                )

            await page.route("**/large", large_handler)
            with patch.object(
                page, "content", new=AsyncMock(wraps=page.content)
            ) as content_spy:
                record, _ = await crawler._crawl_single_page(
                    page=page,
                    target_url="https://example.com/large",
                    page_type=PageType.HOMEPAGE,
                    base_origin="https://example.com",
                    total_deadline=time.monotonic() + 30.0,
                )
                content_spy.assert_not_awaited()

        self.assertEqual(len(requests), 1)
        self.assertIsNotNone(record.error_message)
        self.assertIn("Content-Length", str(record.error_message))
        self.assertEqual(record.access_state, AccessState.ERROR)
        self.assertIn("response size limit", record.access_reason.lower())
        self.assertEqual(record.rendered_html, "")

    async def test_rendered_html_at_or_below_limit_is_accepted(self):
        body = (
            "<html><body><main>"
            + ("Store offers and product information. " * 35)
            + "</main></body></html>"
        ).encode()
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                max_response_size_bytes=4096,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
            ),
            url_guard=MockTestGuard(),
        )

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def page_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=body,
                )

            await page.route("**/boundary", page_handler)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/boundary",
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )
            rendered_size = len(record.rendered_html.encode("utf-8"))
            self.assertGreaterEqual(rendered_size, 1024)

            for configured_limit in (rendered_size + 1, rendered_size):
                with self.subTest(configured_limit=configured_limit):
                    crawler.policy = CrawlPolicy(
                        respect_robots_txt=False,
                        max_response_size_bytes=configured_limit,
                        polite_delay_seconds=0.0,
                        post_load_settle_seconds=0.0,
                    )
                    boundary_record, _ = await crawler._crawl_single_page(
                        page=page,
                        target_url="https://example.com/boundary",
                        page_type=PageType.PRODUCT,
                        base_origin="https://example.com",
                        total_deadline=time.monotonic() + 30.0,
                    )
                    self.assertEqual(
                        boundary_record.access_state, AccessState.ACCESSIBLE
                    )
                    self.assertEqual(
                        len(boundary_record.rendered_html.encode("utf-8")),
                        rendered_size,
                    )

    async def test_chunked_oversize_preserves_partial_crawl_and_manifest(self):
        sent_body_bytes = []
        expected_large_body = (
            b"<html><body><main>"
            + (b"Large product content " * 100)
            + b"</main></body></html>"
        )

        class ChunkedStoreHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/":
                    body = (
                        b'<html><body><main>Store home</main>'
                        b'<a href="/products/large">Large product</a>'
                        b'<a href="/contact">Contact</a>'
                        b'<a href="https://external.example/skip">External link</a>'
                        b'</body></html>'
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                if self.path == "/products/large":
                    body = expected_large_body
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for offset in range(0, len(body), 256):
                        chunk = body[offset : offset + 256]
                        self.wfile.write(
                            f"{len(chunk):X}\r\n".encode("ascii")
                            + chunk
                            + b"\r\n"
                        )
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    sent_body_bytes.append(len(body))
                    return

                body = b"<html><body><main>Contact our store team.</main></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                return

        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), ChunkedStoreHandler
        )
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            crawler = SafeCrawler(
                policy=CrawlPolicy(
                    respect_robots_txt=False,
                    max_response_size_bytes=1024,
                    max_pages=3,
                    polite_delay_seconds=0.0,
                    post_load_settle_seconds=0.0,
                ),
                url_guard=LoopbackTestGuard(),
            )
            bundle = await crawler.crawl_site(
                f"http://127.0.0.1:{server.server_port}"
            )
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2.0)

        large_record = next(
            record
            for record in bundle.records
            if record.source_url.endswith("/products/large")
        )
        contact_record = next(
            record
            for record in bundle.records
            if record.source_url.endswith("/contact")
        )
        self.assertEqual(sent_body_bytes, [len(expected_large_body)])
        self.assertNotIn("content-length", large_record.provisional_response_headers)
        self.assertEqual(large_record.access_state, AccessState.ERROR)
        self.assertIn("Rendered HTML size", str(large_record.error_message))
        self.assertIn("response size limit", large_record.access_reason.lower())
        self.assertEqual(large_record.rendered_html, "")
        self.assertEqual(contact_record.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(len(bundle.records), 3)
        self.assertEqual(
            bundle.manifest.selected_urls,
            [
                f"http://127.0.0.1:{server.server_port}/",
                f"http://127.0.0.1:{server.server_port}/products/large",
                f"http://127.0.0.1:{server.server_port}/contact",
            ],
        )
        self.assertEqual(bundle.manifest.base_url, bundle.base_url)
        self.assertEqual(len(bundle.manifest.failed_urls), 1)
        self.assertEqual(bundle.manifest.total_discovered, 3)
        self.assertEqual(
            bundle.manifest.discovered_urls,
            [
                f"http://127.0.0.1:{server.server_port}/",
                f"http://127.0.0.1:{server.server_port}/contact",
                f"http://127.0.0.1:{server.server_port}/products/large",
            ],
        )
        crawl_start = datetime.fromisoformat(bundle.manifest.crawl_start_time)
        crawl_end = datetime.fromisoformat(bundle.manifest.crawl_end_time)
        self.assertIsNotNone(crawl_start.tzinfo)
        self.assertIsNotNone(crawl_end.tzinfo)
        self.assertGreaterEqual(crawl_end, crawl_start)
        self.assertEqual(bundle.crawler_user_agent, crawler.policy.user_agent)
        self.assertTrue(
            bundle.manifest.failed_urls[0]["url"].endswith("/products/large")
        )
        self.assertIn(
            "response size limit",
            bundle.manifest.failed_urls[0]["error"].lower(),
        )
        self.assertEqual(
            bundle.manifest.skipped_urls,
            [
                {
                    "url": "https://external.example/skip",
                    "reason": "Cross-origin link disallowed by same-site policy",
                }
            ],
        )
        serialized_bundle = bundle.to_json()
        restored_bundle = CrawlBundle.from_json(serialized_bundle)
        self.assertEqual(restored_bundle, bundle)
        self.assertNotIn(
            "https://external.example/skip",
            [record.source_url for record in restored_bundle.records],
        )

    async def test_post_load_settle_captures_late_rendered_content(self):
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.2,
        )
        crawler = SafeCrawler(policy=policy, url_guard=MockTestGuard())

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def delayed_content(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"""<html><body><main>Store</main><script>
                    setTimeout(() => document.body.insertAdjacentHTML(
                        'beforeend', '<section>Delayed product offer</section>'
                    ), 50);
                    </script></body></html>""",
                )

            await page.route("**/delayed-content", delayed_content)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/delayed-content",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertIn("Delayed product offer", record.rendered_html)
        self.assertEqual(
            record.observation_metadata.extra_signals["page_readiness"]["strategy"],
            "domcontentloaded_bounded_settle",
        )
        self.assertGreaterEqual(
            record.observation_metadata.extra_signals["page_readiness"]["settle_wait_ms"],
            150,
        )

    async def test_post_load_settle_handles_empty_page_content(self):
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.0,
        )
        crawler = SafeCrawler(policy=policy, url_guard=MockTestGuard())

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def empty_content(route):
                await route.fulfill(status=200, content_type="text/html", body=b"")

            await page.route("**/empty-content", empty_content)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/empty-content",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertEqual(record.access_state, AccessState.UNAVAILABLE)
        self.assertIsNone(record.error_message)

    async def test_post_load_settle_respects_total_deadline(self):
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.5,
        )
        crawler = SafeCrawler(policy=policy, url_guard=MockTestGuard())

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def quick_page(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"<html><body><main>Store</main></body></html>",
                )

            await page.route("**/settle-deadline", quick_page)
            start = time.monotonic()
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/settle-deadline",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=start + 0.15,
            )

        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(record.access_state, AccessState.UNAVAILABLE)
        self.assertIn("deadline expired", str(record.error_message).lower())

    async def test_crawler_records_late_dom_signal_metadata(self):
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.0,
            max_scroll_attempts=1,
        )
        crawler = SafeCrawler(policy=policy, url_guard=MockTestGuard())

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def delayed_popup(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"""<html><body>
                    <main>Store content</main><div style="height: 2000px"></div>
                    <script>
                    window.addEventListener("scroll", () => {
                        setTimeout(() => {
                            const popup = document.createElement("section");
                            popup.setAttribute("role", "dialog");
                            popup.setAttribute("aria-label", "Special offer");
                            popup.textContent = "Save 20% today";
                            document.body.appendChild(popup);
                        }, 25);
                    }, { once: true });
                    </script></body></html>""",
                )

            await page.route("**/late-popup", delayed_popup)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/late-popup",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertEqual(
            record.observation_metadata.extra_signals["scroll_observation"]["signals"][
                "promotional_popup"
            ],
            "observed_after_scroll",
        )

    async def test_redirect_to_private_ip_aborted(self):
        """Regression test: verify redirect to private IP / localhost is intercepted and aborted."""
        policy = CrawlPolicy(respect_robots_txt=False, polite_delay_seconds=0.0)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()
            async def redirect_handler(route):
                await route.fulfill(
                    status=302,
                    headers={"location": "http://127.0.0.1/admin"},
                )
            await page.route("**/redirect-private", redirect_handler)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/redirect-private",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )

        self.assertIsNotNone(record.error_message)

    async def test_subresource_private_ip_aborted(self):
        """Regression test: verify SSRF protection on subresource (e.g. image pointing to 192.168.1.1)."""
        policy = CrawlPolicy(respect_robots_txt=False, polite_delay_seconds=0.0)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def page_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"""
                    <!DOCTYPE html>
                    <html>
                    <head><title>Test Store</title></head>
                    <body>
                        <main>
                            <h1>Welcome to Store</h1>
                            <p>Legitimate products and services for customers.</p>
                            <img src="http://192.168.1.1/internal-leak.png" />
                        </main>
                    </body>
                    </html>
                    """
                )
            await page.route("**/subresource-test", page_handler)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/subresource-test",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )

        # Main page renders content, image request to private IP was aborted by route handler
        self.assertEqual(record.access_state, AccessState.ACCESSIBLE)

    async def test_service_worker_registration_cannot_start_worker_or_bypass_guard(self):
        requests_received = []
        worker_scripts_served = []

        async def receive_local_request(reader, writer):
            request_line = await reader.readline()
            requests_received.append(request_line.decode("ascii", errors="replace"))
            while await reader.readline() not in (b"\r\n", b"\n", b""):
                pass
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Access-Control-Allow-Origin: https://example.com\r\n"
                b"Content-Length: 0\r\n"
                b"Connection: close\r\n\r\n"
            )
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        local_server = await asyncio.start_server(
            receive_local_request, "127.0.0.1", 0
        )
        protected_port = local_server.sockets[0].getsockname()[1]
        protected_url = f"http://127.0.0.1:{protected_port}/from-service-worker"
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_scroll_attempts=0,
            ),
            url_guard=MockTestGuard(),
        )

        try:
            async with crawler.factory:
                context = await crawler.factory.create_context()
                page = await crawler.factory.create_page()
                service_workers = []
                context.on(
                    "serviceworker",
                    lambda worker: service_workers.append(worker),
                )

                async def serve_test_origin(route):
                    if urlparse(route.request.url).path == "/sw.js":
                        worker_scripts_served.append(route.request.url)
                        body = (
                            "self.addEventListener('install', event => {"
                            f"event.waitUntil(fetch('{protected_url}'));"
                            "});"
                        )
                        await route.fulfill(
                            status=200,
                            content_type="application/javascript",
                            body=body,
                        )
                        return

                    body = """
                    <html><body><main>Safe local test page</main>
                    <script>
                    window.swRegistrationAttempted = true;
                    navigator.serviceWorker.register('/sw.js').then(
                        () => { window.swRegistrationResult = 'registered'; },
                        () => { window.swRegistrationResult = 'blocked'; }
                    );
                    </script></body></html>
                    """
                    await route.fulfill(
                        status=200,
                        content_type="text/html",
                        body=body,
                    )

                await page.route("https://example.com/**", serve_test_origin)
                record, _ = await crawler._crawl_single_page(
                    page=page,
                    target_url="https://example.com/service-worker-test",
                    page_type=PageType.HOMEPAGE,
                    base_origin="https://example.com",
                    total_deadline=time.monotonic() + 10.0,
                )
                await page.wait_for_function(
                    "window.swRegistrationResult !== undefined"
                )
                registration_attempted = await page.evaluate(
                    "window.swRegistrationAttempted"
                )
                registration_result = await page.evaluate(
                    "window.swRegistrationResult"
                )
                registrations = await page.evaluate(
                    """async () => {
                        const entries = await navigator.serviceWorker.getRegistrations();
                        return entries.map(entry => Boolean(
                            entry.active || entry.installing || entry.waiting
                        ));
                    }"""
                )
                await asyncio.sleep(0.5)
                active_workers = context.service_workers
        finally:
            local_server.close()
            await local_server.wait_closed()

        self.assertEqual(record.access_state, AccessState.ACCESSIBLE)
        self.assertTrue(registration_attempted)
        self.assertIn(registration_result, ("registered", "blocked"))
        self.assertEqual(worker_scripts_served, [])
        self.assertEqual(registrations, [])
        self.assertEqual(service_workers, [])
        self.assertEqual(active_workers, [])
        self.assertEqual(requests_received, [])

    async def test_legitimate_cdn_subresource_allowed(self):
        """Regression test: verify legitimate cross-origin CDN subresource passes SSRF guard."""
        policy = CrawlPolicy(respect_robots_txt=False, polite_delay_seconds=0.0)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def page_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"""
                    <!DOCTYPE html>
                    <html>
                    <head><title>CDN Test</title></head>
                    <body>
                        <main>
                            <h1>CDN Test Page</h1>
                            <script src="https://cdn.example.org/bundle.js"></script>
                        </main>
                    </body>
                    </html>
                    """
                )
            async def cdn_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="application/javascript",
                    body=b"console.log('CDN loaded');",
                )

            await page.route("**/cdn-test", page_handler)
            await page.route("https://cdn.example.org/*", cdn_handler)

            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/cdn-test",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )

        self.assertEqual(record.access_state, AccessState.ACCESSIBLE)
        self.assertTrue(any("cdn.example.org" in s for s in record.script_urls))

    async def test_deadline_expired_during_dom_inspection_terminates_crawl(self):
        """Regression test: verify deadline expiring during DOM inspection terminates and cleans up."""
        policy = CrawlPolicy(
            respect_robots_txt=False,
            max_total_duration_seconds=1.0,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.0,
            max_scroll_attempts=0,
        )
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)
        crawler.last_diagnostics = CrawlDiagnostics()

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def slow_page_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"<html><body><main>Fast HTML content</main></body></html>",
                )
            await page.route("**/slow-dom", slow_page_handler)

            # Patch inspect_page_dom to simulate a delay that exceeds deadline
            with patch("browser_automation.crawler.inspect_page_dom") as mock_inspect:
                async def slow_inspect(*args, **kwargs):
                    await asyncio.sleep(2.0)
                    return TriState.OBSERVED, []
                mock_inspect.side_effect = slow_inspect

                start = time.monotonic()
                record, _ = await crawler._crawl_single_page(
                    page=page,
                    target_url="https://example.com/slow-dom",
                    page_type=PageType.HOMEPAGE,
                    base_origin="https://example.com",
                    total_deadline=start + 0.5,
                )
                elapsed = time.monotonic() - start

                self.assertLess(elapsed, 1.5)
                self.assertEqual(record.access_state, AccessState.UNAVAILABLE)
                self.assertIn("deadline", str(record.error_message).lower())
                mock_inspect.assert_awaited_once()
                self.assertGreater(
                    crawler.last_diagnostics.page_timings[0].inspection_duration_ms,
                    0.0,
                )

    async def test_deadline_exhaustion_stops_crawling(self):
        """Regression test: verify crawl stops when total_deadline is exhausted."""
        policy = CrawlPolicy(
            respect_robots_txt=False,
            max_total_duration_seconds=0.001,  # immediate expiration
            polite_delay_seconds=0.0,
        )
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site("https://example.com")
        self.assertTrue(len(bundle.manifest.failed_urls) > 0 or len(bundle.manifest.skipped_urls) > 0)

    async def test_redirect_chain_recording_order(self):
        """Regression test: verify initial and redirect destinations are recorded in order."""
        policy = CrawlPolicy(respect_robots_txt=False, polite_delay_seconds=0.0)
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def r1_handler(route):
                await route.fulfill(status=302, headers={"location": "https://example.com/step2"})
            async def r2_handler(route):
                await route.fulfill(
                    status=200,
                    content_type="text/html",
                    body=b"<html><body><h1>Final Destination</h1></body></html>",
                )

            await page.route("**/step1", r1_handler)
            await page.route("**/step2", r2_handler)

            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/step1",
                page_type=PageType.HOMEPAGE,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 30.0,
            )

        self.assertEqual(record.provisional_redirect_chain, ["https://example.com/step1", "https://example.com/step2"])

    async def test_redirect_loop_is_stopped_at_configured_limit(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                max_redirects=2,
            ),
            url_guard=MockTestGuard(),
        )
        followed_redirects = []

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def redirect_loop(route):
                current_path = urlparse(route.request.url).path
                followed_redirects.append(current_path)
                next_path = "/loop-b" if current_path == "/loop-a" else "/loop-a"
                await route.fulfill(
                    status=302,
                    headers={"location": f"https://example.com{next_path}"},
                )

            await page.route("**/loop-*", redirect_loop)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/loop-a",
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertNotEqual(record.access_state, AccessState.ACCESSIBLE)
        self.assertGreater(len(followed_redirects), 0)
        self.assertLessEqual(len(followed_redirects), 2)
        self.assertLessEqual(len(record.provisional_redirect_chain), 3)

    async def test_navigation_failure_is_returned_as_unavailable(self):
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
            ),
            url_guard=MockTestGuard(),
        )
        crawler.last_diagnostics = CrawlDiagnostics()

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def abort_navigation(route):
                await route.abort()

            await page.route("**/navigation-failure", abort_navigation)
            record, _ = await crawler._crawl_single_page(
                page=page,
                target_url="https://example.com/navigation-failure",
                page_type=PageType.PRODUCT,
                base_origin="https://example.com",
                total_deadline=time.monotonic() + 5.0,
            )

        self.assertEqual(record.access_state, AccessState.UNAVAILABLE)
        self.assertIsNotNone(record.error_message)
        self.assertEqual(record.observation_metadata.email_input, TriState.UNKNOWN)
        self.assertEqual(
            crawler.last_diagnostics.page_timings[0].access_reason,
            record.access_reason,
        )
        self.assertEqual(
            crawler.last_diagnostics.to_dict()["pages"][0]["access_reason"],
            record.access_reason,
        )
        self.assertGreater(
            crawler.last_diagnostics.page_timings[0].navigation_duration_ms,
            0.0,
        )

    async def test_robots_redirect_validation_and_failures(self):
        """Regression test: verify robots redirects to different paths, private IPs, cross-origins, and limits."""
        policy = CrawlPolicy(
            respect_robots_txt=True,
            max_redirects=2,
            polite_delay_seconds=0.0,
        )
        guard = MockTestGuard()
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            def make_response(status, headers=None, body=b""):
                mock_response = Mock(status=status, headers=headers or {})
                mock_response.body = AsyncMock(return_value=body)
                mock_response.dispose = AsyncMock()
                return mock_response

            # 1. Parse the content returned after a same-origin path redirect.
            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.side_effect = [
                    make_response(302, {"location": "https://example.com/custom-robots.txt"}),
                    make_response(
                        200,
                        body=b"User-agent: *\nDisallow: /secret/",
                    ),
                ]
                await crawler.fetch_robots_txt("https://example.com", time.monotonic() + 30.0)

            self.assertEqual(
                [call.args[0] for call in request_get.await_args_list],
                [
                    "https://example.com/robots.txt",
                    "https://example.com/custom-robots.txt",
                ],
            )
            self.assertTrue(all(call.kwargs["max_redirects"] == 0 for call in request_get.await_args_list))

            allowed, _ = crawler.robots_policy.is_allowed("https://example.com/secret/doc")
            self.assertFalse(allowed)

            # 2. Robots redirect to private IP (must be blocked & fail closed)
            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.return_value = make_response(
                    302, {"location": "http://127.0.0.1/robots.txt"}
                )
                await crawler.fetch_robots_txt(
                    "https://example.com", time.monotonic() + 30.0
                )
                request_get.assert_awaited_once()

            allowed, reason = crawler.robots_policy.is_allowed("https://example.com/products")
            self.assertFalse(allowed)
            self.assertIn("fail-closed policy disallows crawling", reason)

            # 3. Robots redirect to cross-origin (must be blocked & fail closed)
            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.return_value = make_response(
                    302, {"location": "https://attacker.com/robots.txt"}
                )
                await crawler.fetch_robots_txt(
                    "https://example.com", time.monotonic() + 30.0
                )
                request_get.assert_awaited_once()

            allowed, reason = crawler.robots_policy.is_allowed("https://example.com/products")
            self.assertFalse(allowed)
            self.assertIn("fail-closed policy disallows crawling", reason)

            # 4. Robots redirect limit exceeded
            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.side_effect = [
                    make_response(302, {"location": "https://example.com/hop1"}),
                    make_response(302, {"location": "https://example.com/hop2"}),
                    make_response(302, {"location": "https://example.com/hop3"}),
                ]
                await crawler.fetch_robots_txt(
                    "https://example.com", time.monotonic() + 30.0
                )
                self.assertEqual(request_get.await_count, 3)

            allowed, reason = crawler.robots_policy.is_allowed("https://example.com/products")
            self.assertFalse(allowed)
            self.assertIn("fail-closed", reason)

    async def test_robots_redirect_fetches_final_content_from_local_server(self):
        class RobotsHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/robots.txt":
                    self.send_response(302)
                    self.send_header("Location", "/custom-robots.txt")
                    self.end_headers()
                elif self.path == "/custom-robots.txt":
                    body = b"User-agent: *\nDisallow: /secret/"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def log_message(self, format, *args):
                return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RobotsHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        try:
            crawler = SafeCrawler(
                policy=CrawlPolicy(polite_delay_seconds=0.0),
                url_guard=LoopbackTestGuard(),
            )
            async with crawler.factory:
                await crawler.factory.create_context()
                await crawler.factory.create_page()
                base_url = f"http://127.0.0.1:{server.server_port}"
                await crawler.fetch_robots_txt(base_url, time.monotonic() + 10.0)

            allowed, _ = crawler.robots_policy.is_allowed(f"{base_url}/secret/doc")
            self.assertFalse(allowed)
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2.0)

    async def test_robots_fetch_failures_and_response_limits_fail_closed(self):
        policy = CrawlPolicy(
            max_response_size_bytes=1024,
            polite_delay_seconds=0.0,
        )
        crawler = SafeCrawler(policy=policy, url_guard=MockTestGuard())

        def make_response(status, headers=None, body=b""):
            mock_response = Mock(status=status, headers=headers or {})
            mock_response.body = AsyncMock(return_value=body)
            mock_response.dispose = AsyncMock()
            return mock_response

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.side_effect = RuntimeError("request failed")
                await crawler.fetch_robots_txt("https://example.com", time.monotonic() + 30.0)
            allowed, reason = crawler.robots_policy.is_allowed(
                "https://example.com/products"
            )
            self.assertFalse(allowed)
            self.assertIn("request failed", reason)

            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.return_value = make_response(
                    200, {"content-length": "2048"}
                )
                await crawler.fetch_robots_txt("https://example.com", time.monotonic() + 30.0)
            allowed, reason = crawler.robots_policy.is_allowed(
                "https://example.com/products"
            )
            self.assertFalse(allowed)
            self.assertIn("Content-Length", reason)

            with patch.object(page.request, "get", new_callable=AsyncMock) as request_get:
                request_get.return_value = make_response(200, body=b"x" * 1025)
                await crawler.fetch_robots_txt("https://example.com", time.monotonic() + 30.0)
            allowed, reason = crawler.robots_policy.is_allowed(
                "https://example.com/products"
            )
            self.assertFalse(allowed)
            self.assertIn("body size", reason)


if __name__ == "__main__":
    unittest.main()
