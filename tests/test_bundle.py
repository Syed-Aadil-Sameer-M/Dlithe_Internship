import unittest
import json
import sys
from browser_automation.bundle import (
    CrawlBundle,
    CrawlRecord,
    CrawlManifest,
    PageType,
    AccessState,
    ObservationMetadata,
    TriState,
)


class CrawlBundleContractTests(unittest.TestCase):

    def test_playwright_independence(self):
        """Verify CrawlBundle can be imported and used without importing Playwright."""
        bundle = CrawlBundle(base_url="https://example.com")
        self.assertNotIn("playwright", sys.modules.get("browser_automation.bundle", "").__dict__)

        record = CrawlRecord(
            canonical_url="https://example.com/p1",
            source_url="https://example.com/p1",
            page_type=PageType.PRODUCT,
            http_status=200,
            content_type="text/html",
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-11-20T12:00:00Z",
            rendered_html="<html><body>Product 1</body></html>",
            visible_text="Product 1",
            script_urls=["https://example.com/app.js"],
        )
        self.assertEqual(record.page_type, PageType.PRODUCT)
        self.assertEqual(record.access_state, AccessState.ACCESSIBLE)

    def test_serialization_and_deserialization(self):
        """Verify deterministic serialization to JSON and back."""
        manifest = CrawlManifest(
            base_url="https://example.com",
            total_discovered=3,
            discovered_urls=["https://example.com", "https://example.com/about", "https://example.com/contact"],
            selected_urls=["https://example.com", "https://example.com/about"],
            skipped_urls=[{"url": "https://example.com/contact", "reason": "Quota"}],
            failed_urls=[],
            crawl_start_time="2026-11-20T12:00:00Z",
            crawl_end_time="2026-11-20T12:01:00Z",
        )
        obs = ObservationMetadata(
            newsletter_form=TriState.OBSERVED,
            email_input=TriState.OBSERVED,
            phone_input=TriState.NOT_OBSERVED,
            observed_form_actions=["/newsletter/subscribe"],
            observed_input_labels=["Email address"],
        )
        record = CrawlRecord(
            canonical_url="https://example.com",
            source_url="https://example.com",
            page_type=PageType.HOMEPAGE,
            http_status=200,
            content_type="text/html; charset=utf-8",
            access_state=AccessState.ACCESSIBLE,
            fetch_timestamp="2026-11-20T12:00:05Z",
            rendered_html="<html><body>Welcome</body></html>",
            visible_text="Welcome",
            script_urls=["https://example.com/analytics.js"],
            observation_metadata=obs,
            provisional_redirect_chain=["https://example.com"],
            provisional_response_headers={"content-type": "text/html"},
        )
        bundle = CrawlBundle(
            base_url="https://example.com",
            records=[record],
            manifest=manifest,
            crawler_user_agent="DLitheBot/1.0",
        )

        json_str = bundle.to_json()
        reconstructed = CrawlBundle.from_json(json_str)

        self.assertEqual(reconstructed.base_url, bundle.base_url)
        self.assertEqual(reconstructed.crawler_user_agent, bundle.crawler_user_agent)
        self.assertEqual(len(reconstructed.records), 1)

        r = reconstructed.records[0]
        self.assertEqual(r.canonical_url, record.canonical_url)
        self.assertEqual(r.page_type, PageType.HOMEPAGE)
        self.assertEqual(r.access_state, AccessState.ACCESSIBLE)
        self.assertEqual(r.observation_metadata.newsletter_form, TriState.OBSERVED)
        self.assertTrue(r.observation_metadata.has_newsletter_form)
        self.assertTrue(r.observation_metadata.has_email_input)
        self.assertEqual(r.observation_metadata.observed_form_actions, ["/newsletter/subscribe"])
        self.assertEqual(reconstructed.manifest.total_discovered, 3)

    def test_empty_and_failed_bundles_are_json_serializable(self):
        empty_bundle = CrawlBundle(
            base_url="https://example.com",
            manifest=CrawlManifest(
                base_url="https://example.com",
                crawl_start_time="2026-11-20T12:00:00+00:00",
                crawl_end_time="2026-11-20T12:00:01+00:00",
            ),
            crawler_user_agent="DLitheBot/1.0",
        )
        empty_data = json.loads(empty_bundle.to_json())
        self.assertEqual(empty_data["records"], [])
        self.assertEqual(empty_data["manifest"]["total_discovered"], 0)
        self.assertEqual(CrawlBundle.from_dict(empty_bundle.to_dict()), empty_bundle)

        blocked_record = CrawlRecord(
            canonical_url="https://example.com/private",
            source_url="https://example.com/private",
            page_type=PageType.PRODUCT,
            http_status=403,
            content_type="text/html",
            access_state=AccessState.BLOCKED,
            fetch_timestamp="2026-11-20T12:00:02+00:00",
            rendered_html="<html><body>Forbidden</body></html>",
            visible_text="Forbidden",
            access_reason="HTTP Access Denied with status code 403",
        )
        failed_record = CrawlRecord(
            canonical_url="https://example.com/missing",
            source_url="https://example.com/missing",
            page_type=PageType.OTHER,
            http_status=None,
            content_type=None,
            access_state=AccessState.ERROR,
            fetch_timestamp="2026-11-20T12:00:03+00:00",
            error_message="Browser navigation exception: connection reset",
        )
        partial_bundle = CrawlBundle(
            base_url="https://example.com",
            records=[blocked_record, failed_record],
            manifest=CrawlManifest(
                base_url="https://example.com",
                total_discovered=3,
                discovered_urls=[
                    "https://example.com",
                    "https://example.com/private",
                    "https://example.com/missing",
                ],
                selected_urls=[
                    "https://example.com",
                    "https://example.com/private",
                    "https://example.com/missing",
                ],
                skipped_urls=[{"url": "https://example.com/skipped", "reason": "Page limit"}],
                failed_urls=[
                    {"url": "https://example.com/private", "error": "Access blocked: HTTP 403"},
                    {"url": "https://example.com/missing", "error": "connection reset"},
                ],
                crawl_start_time="2026-11-20T12:00:00+00:00",
                crawl_end_time="2026-11-20T12:00:04+00:00",
            ),
            crawler_user_agent="DLitheBot/1.0",
        )

        partial_data = partial_bundle.to_dict()
        json.dumps(partial_data)
        reconstructed = CrawlBundle.from_json(partial_bundle.to_json())
        self.assertEqual(reconstructed, partial_bundle)
        self.assertEqual(reconstructed.records[0].access_reason, blocked_record.access_reason)
        self.assertEqual(reconstructed.records[0].rendered_html, blocked_record.rendered_html)
        self.assertIsNone(reconstructed.records[1].http_status)
        self.assertIsNone(reconstructed.records[1].content_type)
        self.assertEqual(reconstructed.records[1].error_message, failed_record.error_message)
        self.assertEqual(reconstructed.manifest.skipped_urls[0]["reason"], "Page limit")
        self.assertEqual(len(reconstructed.manifest.failed_urls), 2)

    def test_access_reasons_round_trip_for_page_outcomes(self):
        outcomes = (
            (AccessState.ACCESSIBLE, 200, "Page successfully rendered and publicly accessible"),
            (AccessState.BLOCKED, 403, "HTTP Access Denied with status code 403"),
            (AccessState.UNAVAILABLE, None, "Navigation timed out"),
        )
        records = [
            CrawlRecord(
                canonical_url=f"https://example.com/{state.value.lower()}",
                source_url=f"https://example.com/{state.value.lower()}",
                page_type=PageType.OTHER,
                http_status=status,
                content_type="text/html" if status is not None else None,
                access_state=state,
                fetch_timestamp="2026-11-20T12:00:00Z",
                access_reason=reason,
            )
            for state, status, reason in outcomes
        ]
        bundle = CrawlBundle(base_url="https://example.com", records=records)

        reconstructed = CrawlBundle.from_json(bundle.to_json())

        self.assertEqual(reconstructed, bundle)
        self.assertEqual(
            [record.access_reason for record in reconstructed.records],
            [reason for _, _, reason in outcomes],
        )

    def test_missing_required_fields_and_malformed_json(self):
        """Regression test: verify deserialization rejects missing required fields and malformed json."""
        # Malformed JSON
        with self.assertRaises(ValueError):
            CrawlBundle.from_json("{broken json")

        # Missing base_url
        with self.assertRaises(ValueError):
            CrawlBundle.from_dict({"records": []})

        # Missing required record fields
        incomplete_record_dict = {
            "base_url": "https://example.com",
            "records": [
                {
                    "canonical_url": "https://example.com",
                    # missing source_url, page_type, access_state, fetch_timestamp
                }
            ]
        }
        with self.assertRaises(ValueError):
            CrawlBundle.from_dict(incomplete_record_dict)

        # Invalid enum values
        invalid_enum_dict = {
            "base_url": "https://example.com",
            "records": [
                {
                    "canonical_url": "https://example.com",
                    "source_url": "https://example.com",
                    "page_type": "invalid_page_type",
                    "access_state": "Accessible",
                    "fetch_timestamp": "2026-11-20T12:00:00Z",
                }
            ]
        }
        with self.assertRaises(ValueError):
            CrawlBundle.from_dict(invalid_enum_dict)


if __name__ == "__main__":
    unittest.main()
