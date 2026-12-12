"""Repeatable benchmark and reliability tests for browser_automation.

Tests:
1. Repeatable benchmark with local test server verifying:
   - Total crawl time
   - Navigation and inspection duration accounting
   - Discovered vs selected vs visited metrics
   - Retry counts and throughput
2. Mixed outcome handling:
   - Accessible pages, 403/blocked pages, 500 error pages, and skipped pages in a single crawl
   - Preservation of partial results in CrawlBundle and CrawlManifest
3. Late-loaded / dynamically rendered DOM verification:
   - wait_for_dom_readiness helper
   - Inspection of DOM elements rendered after initial load
4. Cancellation / deadline timeout:
   - Clean shutdown without leaking Playwright context or pages
"""

import asyncio
from datetime import datetime, timezone
import http.server
import threading
import time
import unittest
from urllib.parse import urlparse
from unittest.mock import patch

from browser_automation.bundle import AccessState, CrawlBundle, PageType, TriState
from browser_automation.crawler import SafeCrawler
from browser_automation.diagnostics import CrawlDiagnostics
from browser_automation.guard import BaseUrlGuard, UrlValidationResult
from browser_automation.inspector import wait_for_dom_readiness
from browser_automation.policy import CrawlPolicy


class LocalStoreHttpHandler(http.server.BaseHTTPRequestHandler):
    """Synthetic local e-commerce store with varied routes and responses."""

    retry_attempts = 0

    def log_message(self, format, *args):
        # Suppress noisy standard HTTP logs during tests
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/robots.txt":
            content = b"User-agent: *\nDisallow: /admin\nAllow: /\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/retry":
            type(self).retry_attempts += 1
            status = 503 if type(self).retry_attempts <= 2 else 200
            content = b"<html><body><main>Retry fixture</main></body></html>"
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path in ("/", "/index.html"):
            content = b"""<!DOCTYPE html>
            <html>
            <head><title>Test Store Home</title></head>
            <body>
                <h1>Welcome to Test Store</h1>
                <nav>
                    <a href="/products/item-1">Product 1</a>
                    <a href="/about">About Us</a>
                    <a href="/contact">Contact</a>
                    <a href="/products/blocked">Exclusive</a>
                    <a href="/products/error">Failing</a>
                </nav>
                <form id="newsletter-form" action="/subscribe" method="POST">
                    <label for="news-email">Email:</label>
                    <input type="email" id="news-email" name="email" placeholder="Your email address" />
                    <button type="submit">Subscribe</button>
                </form>
            </body>
            </html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path in ("/products", "/products/item-1"):
            content = b"""<!DOCTYPE html>
            <html>
            <head><title>Products - Test Store</title></head>
            <body>
                <h1>Catalog</h1>
                <div class="product">Product A - $10</div>
                <div class="product">Product B - $20</div>
            </body>
            </html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/about":
            content = b"""<!DOCTYPE html>
            <html>
            <head><title>About - Test Store</title></head>
            <body>
                <h1>About Us</h1>
                <p>We are a certified benchmark test merchant.</p>
            </body>
            </html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/contact":
            content = b"""<!DOCTYPE html>
            <html>
            <head><title>Contact - Test Store</title></head>
            <body>
                <h1>Contact Us</h1>
                <form action="/contact" method="POST">
                    <label for="user-phone">Phone number:</label>
                    <input type="tel" id="user-phone" name="phone" />
                    <button type="submit">Submit</button>
                </form>
            </body>
            </html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path in ("/blocked", "/products/blocked"):
            # 403 Forbidden Access State simulation
            content = b"<html><head><title>403 Forbidden</title></head><body>Access Denied</body></html>"
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path in ("/error", "/products/error"):
            # 500 Internal Server Error simulation
            content = b"<html><head><title>500 Internal Server Error</title></head><body>Server exploded</body></html>"
            self.send_response(500)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if path == "/dynamic":
            # Late-hydrated DOM
            content = b"""<!DOCTYPE html>
            <html>
            <head><title>Dynamic Hydration Store</title></head>
            <body>
                <h1>Loading app...</h1>
                <div id="app"></div>
                <script>
                    setTimeout(() => {
                        const app = document.getElementById('app');
                        app.innerHTML = '<form id="late-form" action="/opt-in"><label for="e">Newsletter Email</label><input type="email" id="e" name="email" value="" /></form>';
                    }, 100);
                </script>
            </body>
            </html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        self.send_response(404)
        self.end_headers()


class LocalServerGuard(BaseUrlGuard):
    def __init__(self, port: int):
        self.port = port

    def validate_url(self, url: str) -> UrlValidationResult:
        parsed = urlparse(url)
        if parsed.hostname in ("127.0.0.1", "localhost") and parsed.port == self.port:
            return UrlValidationResult(is_safe=True, normalized_url=url)
        return UrlValidationResult(is_safe=False, reason="Only designated local server allowed")


class BenchmarkAndReliabilityTests(unittest.IsolatedAsyncioTestCase):
    server: http.server.HTTPServer
    server_thread: threading.Thread
    port: int

    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), LocalStoreHttpHandler)
        cls.port = cls.server.server_port
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    async def test_repeatable_benchmark_and_diagnostics(self):
        """Benchmark 4 pages on synthetic local store and assert diagnostics accuracy."""
        base_url = f"http://127.0.0.1:{self.port}/"
        policy = CrawlPolicy(
            max_pages=4,
            max_retries=0,
            max_total_duration_seconds=15.0,
            polite_delay_seconds=0.01,
            post_load_settle_seconds=0.05,
            respect_robots_txt=True,
            max_scroll_attempts=1,
        )
        guard = LocalServerGuard(self.port)
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site(base_url)

        # 1. Contract integrity assertions
        self.assertIsInstance(bundle, CrawlBundle)
        self.assertEqual(bundle.base_url, base_url)
        self.assertGreaterEqual(len(bundle.records), 1)
        self.assertLessEqual(len(bundle.records), 4)

        # 2. Diagnostics observability assertions
        diag = crawler.last_diagnostics
        self.assertIsNotNone(diag)
        self.assertGreater(diag.total_duration_seconds, 0.0)
        self.assertGreaterEqual(diag.robots_fetch_duration_ms, 0.0)
        self.assertGreater(diag.total_visited, 0)
        self.assertEqual(diag.total_visited, len(bundle.records))
        self.assertEqual(len(diag.page_timings), len(bundle.records))
        self.assertEqual(
            sum(diag.access_state_distribution.values()), len(bundle.records)
        )
        self.assertEqual(
            diag.total_retries,
            sum(timing.retries_count for timing in diag.page_timings),
        )
        self.assertAlmostEqual(
            diag.total_navigation_duration_ms,
            sum(timing.navigation_duration_ms for timing in diag.page_timings),
        )
        self.assertAlmostEqual(
            diag.total_inspection_duration_ms,
            sum(timing.inspection_duration_ms for timing in diag.page_timings),
        )

        # Check stage breakdown
        self.assertGreaterEqual(diag.total_navigation_duration_ms, 0.0)
        self.assertGreaterEqual(diag.total_inspection_duration_ms, 0.0)

        diag_dict = diag.to_dict()
        self.assertIn("stages", diag_dict)
        self.assertIn("counts", diag_dict)
        self.assertIn("pages", diag_dict)
        self.assertEqual(diag_dict["counts"]["visited"], len(bundle.records))

        # Check homepage observation signals
        hp_record = bundle.records[0]
        self.assertEqual(hp_record.page_type, PageType.HOMEPAGE)
        self.assertEqual(hp_record.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(hp_record.observation_metadata.newsletter_form, TriState.OBSERVED)
        self.assertEqual(hp_record.observation_metadata.email_input, TriState.OBSERVED)

    async def test_retry_metrics_with_zero_backoff(self):
        LocalStoreHttpHandler.retry_attempts = 0
        url = f"http://127.0.0.1:{self.port}/retry"
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                max_pages=1,
                max_retries=2,
                retry_backoff_base_seconds=0.0,
                max_retry_delay_seconds=0.0,
                max_total_duration_seconds=10.0,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                respect_robots_txt=False,
                max_scroll_attempts=0,
            ),
            url_guard=LocalServerGuard(self.port),
        )

        bundle = await crawler.crawl_site(url)

        self.assertEqual(LocalStoreHttpHandler.retry_attempts, 3)
        self.assertEqual(len(bundle.records), 1)
        self.assertEqual(bundle.records[0].access_state, AccessState.ACCESSIBLE)
        self.assertEqual(crawler.last_diagnostics.total_retries, 2)
        self.assertEqual(crawler.last_diagnostics.page_timings[0].retries_count, 2)

    async def test_mixed_crawl_outcomes_preservation(self):
        """Verify crawl preserves partial results with accessible, blocked, and failed pages."""
        base_url = f"http://127.0.0.1:{self.port}/"
        policy = CrawlPolicy(
            max_pages=5,
            max_retries=0,
            polite_delay_seconds=0.01,
            post_load_settle_seconds=0.02,
            respect_robots_txt=False,
            max_scroll_attempts=0,
        )
        guard = LocalServerGuard(self.port)
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site(base_url)

        # Manifest contains discovered, selected, and failed
        manifest = bundle.manifest
        self.assertIsNotNone(manifest)
        self.assertGreater(manifest.total_discovered, 0)
        self.assertGreater(len(manifest.selected_urls), 0)

        # Check that records contain mixed states
        access_states = {r.access_state for r in bundle.records}
        self.assertIn(AccessState.ACCESSIBLE, access_states)
        self.assertTrue(
            AccessState.BLOCKED in access_states or AccessState.ERROR in access_states,
            f"Expected BLOCKED or ERROR in access_states, got {access_states}"
        )

        # Verify failed_urls list in manifest preserved partial failures
        self.assertGreater(len(manifest.failed_urls), 0)
        self.assertTrue(
            any(
                entry["url"].endswith("/products/error")
                and "500" in entry["error"]
                for entry in manifest.failed_urls
            )
        )

        diag = crawler.last_diagnostics
        self.assertIsNotNone(diag)
        self.assertGreater(diag.total_visited, 1)

    async def test_diagnostics_are_finalized_on_max_pages_early_return(self):
        base_url = f"http://127.0.0.1:{self.port}/"
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                max_pages=1,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                respect_robots_txt=False,
                max_scroll_attempts=0,
            ),
            url_guard=LocalServerGuard(self.port),
        )

        bundle = await crawler.crawl_site(base_url)

        self.assertEqual(len(bundle.records), 1)
        self.assertTrue(crawler.last_diagnostics.end_time_iso)
        self.assertGreater(crawler.last_diagnostics.total_duration_seconds, 0.0)
        self.assertEqual(crawler.last_diagnostics.total_visited, len(bundle.records))

    async def test_http_404_is_preserved_in_failed_manifest(self):
        missing_url = f"http://127.0.0.1:{self.port}/missing"
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                max_pages=1,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                respect_robots_txt=False,
                max_scroll_attempts=0,
            ),
            url_guard=LocalServerGuard(self.port),
        )

        bundle = await crawler.crawl_site(missing_url)

        self.assertEqual(len(bundle.records), 1)
        self.assertEqual(bundle.records[0].access_state, AccessState.UNAVAILABLE)
        self.assertIsNone(bundle.records[0].error_message)
        self.assertTrue(
            any(
                failure["url"] == missing_url and "404" in failure["error"]
                for failure in bundle.manifest.failed_urls
            )
        )
        self.assertEqual(crawler.last_diagnostics.total_failed, 1)

    async def test_external_task_cancellation_closes_browser_resources(self):
        base_url = f"http://127.0.0.1:{self.port}/"
        crawler = SafeCrawler(
            policy=CrawlPolicy(
                max_total_duration_seconds=15.0,
                polite_delay_seconds=0.0,
                respect_robots_txt=False,
            ),
            url_guard=LocalServerGuard(self.port),
        )
        navigation_started = asyncio.Event()

        async def wait_for_cancellation(*args, **kwargs):
            navigation_started.set()
            await asyncio.Event().wait()

        with patch.object(
            crawler, "_crawl_single_page", side_effect=wait_for_cancellation
        ):
            crawl_task = asyncio.create_task(crawler.crawl_site(base_url))
            await asyncio.wait_for(navigation_started.wait(), timeout=10.0)
            crawl_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await crawl_task

        self.assertIsNone(crawler.factory.page)
        self.assertIsNone(crawler.factory.context)
        self.assertIsNone(crawler.factory.browser)
        self.assertTrue(crawler.last_diagnostics.end_time_iso)

    async def test_late_loaded_dom_and_dom_readiness(self):
        """Verify dynamic hydration handling with wait_for_dom_readiness."""
        url = f"http://127.0.0.1:{self.port}/dynamic"
        policy = CrawlPolicy(
            max_pages=1,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.25,  # Settle allows setTimeout(100) to fire
            respect_robots_txt=False,
        )
        guard = LocalServerGuard(self.port)
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site(url)
        self.assertEqual(len(bundle.records), 1)
        record = bundle.records[0]

        # The dynamically added email input should be observed
        self.assertEqual(record.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(record.observation_metadata.email_input, TriState.OBSERVED)
        self.assertEqual(record.observation_metadata.newsletter_form, TriState.OBSERVED)

    async def test_crawler_cancellation_and_resource_cleanup(self):
        """Verify crawler handles cancellation or abort cleanly without leaving open resources."""
        base_url = f"http://127.0.0.1:{self.port}/"
        # Ultra-short deadline to trigger cancellation/timeout
        policy = CrawlPolicy(
            max_pages=5,
            max_total_duration_seconds=0.001,
            polite_delay_seconds=0.5,
            respect_robots_txt=False,
        )
        guard = LocalServerGuard(self.port)
        crawler = SafeCrawler(policy=policy, url_guard=guard)

        bundle = await crawler.crawl_site(base_url)
        self.assertIsInstance(bundle, CrawlBundle)
        # Verify factory resources are closed
        self.assertIsNone(crawler.factory.page)
        self.assertIsNone(crawler.factory.context)
        self.assertIsNone(crawler.factory.browser)

        # Verify diagnostics recorded failure and finalized properly
        diag = crawler.last_diagnostics
        self.assertIsNotNone(diag)
        self.assertGreater(diag.total_duration_seconds, 0.0)
        self.assertEqual(diag.total_visited, len(bundle.records))

    async def test_wait_for_dom_readiness_utility(self):
        """Test wait_for_dom_readiness behavior on interactive document and timeout."""
        guard = LocalServerGuard(self.port)
        crawler = SafeCrawler(url_guard=guard)
        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()
            await page.goto(f"http://127.0.0.1:{self.port}/")
            ready = await wait_for_dom_readiness(page, timeout_ms=500)
            self.assertTrue(ready)
