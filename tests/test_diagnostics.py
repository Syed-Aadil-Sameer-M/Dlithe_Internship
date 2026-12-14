import json
import unittest

from browser_automation.diagnostics import CrawlDiagnostics, PageTiming


class CrawlDiagnosticsSerializationTests(unittest.TestCase):
    def test_page_access_reasons_round_trip_for_each_access_state(self):
        diagnostics = CrawlDiagnostics(base_url="https://example.com")
        for state, reason in (
            ("ACCESSIBLE", None),
            ("BLOCKED", "HTTP Access Denied with status code 403"),
            ("UNAVAILABLE", "Navigation timed out"),
        ):
            diagnostics.record_page_timing(
                PageTiming(
                    url=f"https://example.com/{state.lower()}",
                    page_type="other",
                    access_state=state,
                    access_reason=reason,
                )
            )

        serialized = json.loads(json.dumps(diagnostics.to_dict()))

        self.assertEqual(
            [page["access_state"] for page in serialized["pages"]],
            ["ACCESSIBLE", "BLOCKED", "UNAVAILABLE"],
        )
        self.assertEqual(
            [page["access_reason"] for page in serialized["pages"]],
            [None, "HTTP Access Denied with status code 403", "Navigation timed out"],
        )


if __name__ == "__main__":
    unittest.main()
