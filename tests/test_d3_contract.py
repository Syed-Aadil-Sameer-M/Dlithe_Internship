"""D2 -> D3 CrawlBundle interface verification and regression tests.

Verifies the canonical integration contract:
    crawl_site(base_url) -> CrawlBundle -> CrawlRecord[]

Covers:
1. Presence of all D3-required CrawlRecord and ObservationMetadata fields at runtime and after JSON round-trip.
2. Exact serialized TriState representation ("observed", "not_observed", "unknown").
3. Missing evidence / blocked / incomplete inspection preservation as UNKNOWN (never NOT_OBSERVED).
4. Field-only phone input evidence and popup evidence without unsupported discount/validity inventions.
5. Independence of modal detection vs form detection.
6. Evidence provenance (source_url, canonical_url, fetch_timestamp) and cross-record isolation on reused pages.
"""

from datetime import datetime
import http.server
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

from browser_automation.bundle import (
    AccessState,
    CrawlBundle,
    CrawlRecord,
    ObservationMetadata,
    PageType,
    TriState,
)
from browser_automation.crawler import SafeCrawler
from browser_automation.factory import BrowserFactory
from browser_automation.guard import BaseUrlGuard, UrlValidationResult
from browser_automation.inspector import inspect_page_dom
from browser_automation.policy import CrawlPolicy


class AllowExampleOriginGuard(BaseUrlGuard):
    def validate_url(self, url: str) -> UrlValidationResult:
        parsed = urlparse(url)
        if parsed.hostname == "example.com" and parsed.scheme in ("http", "https"):
            return UrlValidationResult(is_safe=True, normalized_url=url)
        return UrlValidationResult(is_safe=False, reason="Only example.com fixture allowed")


class LoopbackPortGuard(BaseUrlGuard):
    def __init__(self, port: int):
        self.port = port

    def validate_url(self, url: str) -> UrlValidationResult:
        parsed = urlparse(url)
        if parsed.hostname == "127.0.0.1" and parsed.port == self.port and parsed.scheme == "http":
            return UrlValidationResult(is_safe=True, normalized_url=url)
        return UrlValidationResult(is_safe=False, reason="Only local test server allowed")


class D2ToD3ContractTests(unittest.IsolatedAsyncioTestCase):

    def test_serialized_integration_sample_is_consumable_without_crawler(self):
        sample_path = Path(__file__).parent / "fixtures" / "d3_crawl_bundle_sample.json"
        sample_json = sample_path.read_text(encoding="utf-8")
        bundle = CrawlBundle.from_json(sample_json)

        self.assertEqual(json.loads(bundle.to_json()), json.loads(sample_json))
        self.assertEqual(
            [record.observation_metadata.newsletter_form for record in bundle.records],
            [TriState.OBSERVED, TriState.NOT_OBSERVED, TriState.UNKNOWN],
        )
        self.assertEqual(
            [record.fetch_timestamp for record in bundle.records],
            [
                "2026-12-01T10:00:00+00:00",
                "2026-12-01T10:00:01+00:00",
                "2026-12-01T10:00:02+00:00",
            ],
        )

    def test_tristate_serialized_values_and_missing_key_preservation(self):
        """Verify exact TriState wire values and that missing deserialized keys stay UNKNOWN."""
        self.assertEqual(TriState.OBSERVED.value, "observed")
        self.assertEqual(TriState.NOT_OBSERVED.value, "not_observed")
        self.assertEqual(TriState.UNKNOWN.value, "unknown")

        obs = ObservationMetadata(
            newsletter_form=TriState.OBSERVED,
            email_input=TriState.NOT_OBSERVED,
            phone_input=TriState.UNKNOWN,
            promotional_popup=TriState.NOT_OBSERVED,
            dialog_modal=TriState.UNKNOWN,
            cookie_banner=TriState.NOT_OBSERVED,
            observed_form_actions=["/subscribe"],
            observed_input_labels=["Email"],
            extra_signals={"custom": True},
        )
        record = CrawlRecord(
            canonical_url="https://example.com/p1",
            source_url="https://example.com/p1",
            page_type=PageType.PRODUCT,
            http_status=200,
            content_type="text/html",
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-12-01T10:00:00+00:00",
            rendered_html="<html><body>Hello</body></html>",
            visible_text="Hello",
            script_urls=["https://example.com/app.js"],
            observation_metadata=obs,
        )
        bundle = CrawlBundle(base_url="https://example.com", records=[record])

        raw_dict = json.loads(bundle.to_json())
        raw_obs = raw_dict["records"][0]["observation_metadata"]
        self.assertEqual(raw_obs["newsletter_form"], "observed")
        self.assertEqual(raw_obs["email_input"], "not_observed")
        self.assertEqual(raw_obs["phone_input"], "unknown")
        self.assertEqual(raw_obs["promotional_popup"], "not_observed")
        self.assertEqual(raw_obs["dialog_modal"], "unknown")

        restored = CrawlBundle.from_json(bundle.to_json())
        restored_obs = restored.records[0].observation_metadata
        self.assertEqual(restored_obs.newsletter_form, TriState.OBSERVED)
        self.assertEqual(restored_obs.email_input, TriState.NOT_OBSERVED)
        self.assertEqual(restored_obs.phone_input, TriState.UNKNOWN)
        self.assertEqual(restored_obs.dialog_modal, TriState.UNKNOWN)

        # Missing keys in deserialized observation_metadata must become UNKNOWN, never NOT_OBSERVED
        partial_dict = {
            "base_url": "https://example.com",
            "records": [
                {
                    "canonical_url": "https://example.com/blocked",
                    "source_url": "https://example.com/blocked",
                    "page_type": "other",
                    "access_state": "Blocked",
                    "fetch_timestamp": "2026-12-01T10:01:00+00:00",
                    "observation_metadata": {},
                }
            ],
        }
        partial_bundle = CrawlBundle.from_dict(partial_dict)
        p_obs = partial_bundle.records[0].observation_metadata
        self.assertEqual(p_obs.newsletter_form, TriState.UNKNOWN)
        self.assertEqual(p_obs.email_input, TriState.UNKNOWN)
        self.assertEqual(p_obs.phone_input, TriState.UNKNOWN)
        self.assertEqual(p_obs.promotional_popup, TriState.UNKNOWN)
        self.assertEqual(p_obs.dialog_modal, TriState.UNKNOWN)
        self.assertEqual(p_obs.cookie_banner, TriState.UNKNOWN)

    async def test_blocked_403_page_yields_unknown_observations_and_skips_inspection(self):
        """Scenario 3: HTTP 403 block before inspection yields UNKNOWN for all signals."""
        policy = CrawlPolicy(
            respect_robots_txt=False,
            polite_delay_seconds=0.0,
            post_load_settle_seconds=0.2,
            max_retries=0,
        )
        crawler = SafeCrawler(policy=policy, url_guard=AllowExampleOriginGuard())

        async with crawler.factory:
            await crawler.factory.create_context()
            page = await crawler.factory.create_page()

            async def forbidden_handler(route):
                # Even if a 403 page happens to render HTML text/elements,
                # it must NOT be inspected as store DOM evidence.
                await route.fulfill(
                    status=403,
                    content_type="text/html",
                    body=(
                        b"<html><body><h1>403 Forbidden</h1>"
                        b"<form action='/appeal'><input type='email' name='email'></form>"
                        b"</body></html>"
                    ),
                )

            await page.route("https://example.com/blocked-page", forbidden_handler)
            with patch(
                "browser_automation.crawler.inspect_page_dom",
                side_effect=AssertionError("inspect_page_dom must not run on 403 blocked pages"),
            ):
                record, extracted_links = await crawler._crawl_single_page(
                    page=page,
                    target_url="https://example.com/blocked-page",
                    page_type=PageType.PRODUCT,
                    base_origin="https://example.com",
                    total_deadline=time.monotonic() + 10.0,
                )

        self.assertEqual(record.http_status, 403)
        self.assertEqual(record.access_state, AccessState.BLOCKED)
        self.assertEqual(extracted_links, [])
        self.assertEqual(record.script_urls, [])
        obs = record.observation_metadata
        self.assertEqual(obs.newsletter_form, TriState.UNKNOWN)
        self.assertEqual(obs.email_input, TriState.UNKNOWN)
        self.assertEqual(obs.phone_input, TriState.UNKNOWN)
        self.assertEqual(obs.promotional_popup, TriState.UNKNOWN)
        self.assertEqual(obs.dialog_modal, TriState.UNKNOWN)
        self.assertEqual(obs.cookie_banner, TriState.UNKNOWN)

    async def test_incomplete_scroll_window_marks_unobserved_signals_unknown(self):
        """Scenario 4: Incomplete inspection converts unobserved signals to UNKNOWN, never NOT_OBSERVED."""
        factory = BrowserFactory()
        async with factory:
            await factory.create_context()
            page = await factory.create_page()
            await page.set_content(
                """
                <html><body>
                    <label for="phone-field">Mobile Phone</label>
                    <input id="phone-field" type="tel" name="phone" value="+15550199" />
                </body></html>
                """
            )
            with patch.object(
                page, "evaluate", side_effect=RuntimeError("scroll failed mid-inspection")
            ):
                obs, _ = await inspect_page_dom(page, max_scroll_attempts=2)

        # Observed before failure stays OBSERVED; unobserved signals become UNKNOWN
        self.assertEqual(obs.phone_input, TriState.OBSERVED)
        self.assertEqual(obs.newsletter_form, TriState.UNKNOWN)
        self.assertEqual(obs.email_input, TriState.UNKNOWN)
        self.assertEqual(obs.promotional_popup, TriState.UNKNOWN)
        self.assertEqual(obs.dialog_modal, TriState.UNKNOWN)
        self.assertFalse(obs.extra_signals["scroll_observation"]["window_complete"])
        self.assertNotIn("15550199", repr(obs))

    async def test_modal_popup_and_form_signals_remain_independent_without_invention(self):
        """Scenarios 5, 6, 7: Phone field-only, popup without discount/validity invention, modal != form."""
        factory = BrowserFactory()
        async with factory:
            await factory.create_context()
            page = await factory.create_page()

            # Modal with promo text, NO form
            await page.set_content(
                """
                <html><body>
                    <div role="dialog" aria-label="Special Offer">
                        <h2>Flash Promo!</h2>
                        <p>20% off today only</p>
                    </div>
                </body></html>
                """
            )
            modal_only_obs, _ = await inspect_page_dom(page, max_scroll_attempts=0)
            self.assertEqual(modal_only_obs.dialog_modal, TriState.OBSERVED)
            self.assertEqual(modal_only_obs.promotional_popup, TriState.OBSERVED)
            self.assertEqual(modal_only_obs.newsletter_form, TriState.NOT_OBSERVED)
            # Ensure no invented discount/validity keys exist
            self.assertNotIn("discount_amount", modal_only_obs.extra_signals)
            self.assertNotIn("promo_validity", modal_only_obs.extra_signals)
            self.assertNotIn("discount", modal_only_obs.extra_signals)

            # Newsletter form without modal, plus phone input with sensitive value
            await page.set_content(
                """
                <html><body>
                    <form action="/newsletter/signup">
                        <label for="nl-email">Newsletter Email</label>
                        <input id="nl-email" type="email" name="email" value="user@secret.test" />
                        <label for="nl-phone">Phone</label>
                        <input id="nl-phone" type="tel" name="phone" value="555-867-5309" />
                    </form>
                </body></html>
                """
            )
            form_only_obs, _ = await inspect_page_dom(page, max_scroll_attempts=0)
            self.assertEqual(form_only_obs.newsletter_form, TriState.OBSERVED)
            self.assertEqual(form_only_obs.email_input, TriState.OBSERVED)
            self.assertEqual(form_only_obs.phone_input, TriState.OBSERVED)
            self.assertEqual(form_only_obs.dialog_modal, TriState.NOT_OBSERVED)
            self.assertEqual(form_only_obs.promotional_popup, TriState.NOT_OBSERVED)
            self.assertNotIn("user@secret.test", repr(form_only_obs))
            self.assertNotIn("555-867-5309", repr(form_only_obs))

    async def test_end_to_end_crawl_bundle_d3_contract_provenance_and_isolation(self):
        """Verify end-to-end crawl_site -> CrawlBundle -> CrawlRecord[] D3 contract & provenance."""

        class ContractStoreHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_GET(self):
                path = urlparse(self.path).path
                if path == "/":
                    body = (
                        b"<html><head><script src='/static/home.js'></script></head><body>"
                        b"<main><h1>Store Home</h1></main>"
                        b"<nav>"
                        b"<a href='/products/shirt'>Shirt</a>"
                        b"<a href='/products/blocked'>VIP</a>"
                        b"<a href='/about'>About</a>"
                        b"<a href='/contact'>Contact</a>"
                        b"</nav>"
                        b"<form action='/subscribe'>"
                        b"<label for='home-email'>Newsletter Email</label>"
                        b"<input id='home-email' type='email' name='email' />"
                        b"</form>"
                        b"</body></html>"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path == "/products/shirt":
                    self.send_response(302)
                    self.send_header("Location", "/products/shirt-canonical")
                    self.end_headers()
                elif path == "/products/shirt-canonical":
                    body = (
                        b"<html><head><script src='/static/product.js'></script></head><body>"
                        b"<main><h1>Cotton Shirt</h1><p>No newsletter here.</p></main>"
                        b"</body></html>"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path == "/products/blocked":
                    body = b"<html><body>Access Denied<form action='/appeal'><input type='email' name='email'></form></body></html>"
                    self.send_response(403)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path == "/about":
                    # Close connection without response headers to simulate mid-crawl transport failure
                    self.close_connection = True
                elif path == "/contact":
                    body = (
                        b"<html><body><main><h1>Contact</h1></main>"
                        b"<label for='c-phone'>Support Phone</label>"
                        b"<input id='c-phone' type='tel' name='phone' />"
                        b"</body></html>"
                    )
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path in ("/static/home.js", "/static/product.js"):
                    body = b"// script"
                    self.send_response(200)
                    self.send_header("Content-Type", "application/javascript")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ContractStoreHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        base = f"http://127.0.0.1:{server.server_port}"

        try:
            policy = CrawlPolicy(
                respect_robots_txt=False,
                polite_delay_seconds=0.0,
                post_load_settle_seconds=0.0,
                max_pages=5,
                max_retries=0,
                max_scroll_attempts=0,
            )
            crawler = SafeCrawler(
                policy=policy,
                url_guard=LoopbackPortGuard(server.server_port),
            )
            bundle = await crawler.crawl_site(f"{base}/")
        finally:
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2.0)

        # Verify JSON serialization and round-trip reconstruction
        serialized = bundle.to_json()
        raw_payload = json.loads(serialized)
        reconstructed = CrawlBundle.from_json(serialized)

        self.assertEqual(len(bundle.records), 5)
        self.assertEqual(len(reconstructed.records), 5)

        required_record_fields = (
            "source_url",
            "canonical_url",
            "page_type",
            "rendered_html",
            "visible_text",
            "http_status",
            "access_state",
            "observation_metadata",
            "script_urls",
            "fetch_timestamp",
        )
        required_obs_fields = (
            "newsletter_form",
            "email_input",
            "phone_input",
            "promotional_popup",
            "dialog_modal",
            "observed_form_actions",
            "observed_input_labels",
            "extra_signals",
        )

        for raw_rec, rec in zip(raw_payload["records"], reconstructed.records):
            for field_name in required_record_fields:
                self.assertIn(field_name, raw_rec)
                self.assertTrue(hasattr(rec, field_name))
            self.assertEqual(rec.source_url, raw_rec["source_url"])
            self.assertEqual(rec.canonical_url, raw_rec["canonical_url"])
            self.assertEqual(rec.fetch_timestamp, raw_rec["fetch_timestamp"])
            # Verify valid ISO-8601 fetch_timestamp
            parsed_ts = datetime.fromisoformat(rec.fetch_timestamp)
            self.assertIsNotNone(parsed_ts.tzinfo)
            for obs_field in required_obs_fields:
                self.assertIn(obs_field, raw_rec["observation_metadata"])
                self.assertTrue(hasattr(rec.observation_metadata, obs_field))

        by_source = {r.source_url: r for r in reconstructed.records}

        # 1. Homepage: observed newsletter + email
        home = by_source[f"{base}/"]
        self.assertEqual(home.page_type, PageType.HOMEPAGE)
        self.assertEqual(home.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(home.observation_metadata.newsletter_form, TriState.OBSERVED)
        self.assertEqual(home.observation_metadata.email_input, TriState.OBSERVED)
        self.assertEqual(home.script_urls, ["/static/home.js"])

        # 2. Redirected product: source_url != canonical_url, NOT_OBSERVED newsletter
        product = by_source[f"{base}/products/shirt"]
        self.assertEqual(product.canonical_url, f"{base}/products/shirt-canonical")
        self.assertEqual(product.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(product.observation_metadata.newsletter_form, TriState.NOT_OBSERVED)
        self.assertEqual(product.script_urls, ["/static/product.js"])

        # 3. Blocked 403 product: BLOCKED & UNKNOWN (never NOT_OBSERVED or OBSERVED)
        blocked = by_source[f"{base}/products/blocked"]
        self.assertEqual(blocked.http_status, 403)
        self.assertEqual(blocked.access_state, AccessState.BLOCKED)
        self.assertEqual(blocked.observation_metadata.newsletter_form, TriState.UNKNOWN)
        self.assertEqual(blocked.observation_metadata.email_input, TriState.UNKNOWN)
        self.assertEqual(blocked.script_urls, [])

        # 4. Failed /about on reused page: independent provenance (not homepage URL/content) & UNKNOWN
        about = by_source[f"{base}/about"]
        self.assertEqual(about.canonical_url, f"{base}/about")
        self.assertIn(about.access_state, (AccessState.UNAVAILABLE, AccessState.ERROR))
        self.assertEqual(about.rendered_html, "")
        self.assertEqual(about.visible_text, "")
        self.assertEqual(about.script_urls, [])
        self.assertEqual(about.observation_metadata.newsletter_form, TriState.UNKNOWN)
        self.assertEqual(about.observation_metadata.email_input, TriState.UNKNOWN)

        # 5. Contact page after failed /about: still accessible, phone_input OBSERVED, newsletter NOT_OBSERVED
        contact = by_source[f"{base}/contact"]
        self.assertEqual(contact.canonical_url, f"{base}/contact")
        self.assertEqual(contact.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(contact.observation_metadata.phone_input, TriState.OBSERVED)
        self.assertEqual(contact.observation_metadata.newsletter_form, TriState.NOT_OBSERVED)


if __name__ == "__main__":
    unittest.main()
