import unittest
from browser_automation.discovery import (
    HomepageLinkEvidence,
    classify_page_type,
    discover_and_select_pages,
)
from browser_automation.bundle import PageType


class PageDiscoveryTests(unittest.TestCase):

    def test_classify_page_type(self):
        base = "https://example.com"
        self.assertEqual(classify_page_type("https://example.com", base), PageType.HOMEPAGE)
        self.assertEqual(classify_page_type("https://example.com/", base), PageType.HOMEPAGE)
        self.assertEqual(classify_page_type("https://example.com/collections/summer", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/category", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/category/", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/category/computers", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/categories", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/categories/computers", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/categoryx", base), PageType.OTHER)
        self.assertEqual(classify_page_type("https://example.com/category/shoes", base), PageType.COLLECTION)
        self.assertEqual(classify_page_type("https://example.com/products/leather-bag", base), PageType.PRODUCT)
        self.assertEqual(classify_page_type("https://example.com/about-us", base), PageType.ABOUT)
        self.assertEqual(classify_page_type("https://example.com/pages/contact", base), PageType.CONTACT)
        self.assertEqual(classify_page_type("https://example.com/terms-and-conditions", base), PageType.OTHER)

    def test_generic_root_categories_require_navigation_and_matching_label_evidence(self):
        base = "https://example.com"
        links = ["/computers", "/phones", "/about", "/contact"]
        evidence = [
            HomepageLinkEvidence(
                href="/computers",
                anchor_text="Computers",
                in_primary_navigation=True,
            ),
            HomepageLinkEvidence(
                href="/phones",
                anchor_text="Phones",
                in_primary_navigation=True,
            ),
            HomepageLinkEvidence(
                href="/about",
                anchor_text="About",
                in_primary_navigation=True,
            ),
            HomepageLinkEvidence(
                href="/contact",
                anchor_text="Contact",
                in_primary_navigation=True,
            ),
        ]

        selected, _, _ = discover_and_select_pages(
            base_url=base,
            extracted_links=links,
            homepage_link_evidence=evidence,
        )

        selected_by_url = dict(selected)
        self.assertEqual(selected_by_url[f"{base}/computers"], PageType.COLLECTION)
        self.assertEqual(selected_by_url[f"{base}/phones"], PageType.COLLECTION)
        self.assertEqual(selected_by_url[f"{base}/about"], PageType.ABOUT)
        self.assertEqual(selected_by_url[f"{base}/contact"], PageType.CONTACT)

    def test_identifiable_category_navigation_is_category_evidence(self):
        base = "https://example.com"
        selected, _, _ = discover_and_select_pages(
            base_url=base,
            extracted_links=["/audio"],
            homepage_link_evidence=[
                HomepageLinkEvidence(
                    href="/audio",
                    anchor_text="Audio",
                    in_category_navigation=True,
                )
            ],
        )

        self.assertIn(
            (f"{base}/audio", PageType.COLLECTION),
            selected,
        )

    def test_generic_root_paths_without_category_evidence_remain_other(self):
        base = "https://example.com"
        utility_paths = (
            "/login",
            "/account",
            "/cart",
            "/checkout",
            "/search",
            "/terms-and-conditions",
            "/account-help",
            "/blog-posts",
        )
        links = ["/computers", "/phones", *utility_paths]

        selected, discovered, _ = discover_and_select_pages(
            base_url=base,
            extracted_links=links,
        )

        self.assertEqual(selected, [(f"{base}/", PageType.HOMEPAGE)])
        self.assertIn(f"{base}/computers", discovered)
        self.assertIn(f"{base}/phones", discovered)
        self.assertEqual(classify_page_type(f"{base}/computers", base), PageType.OTHER)
        self.assertEqual(classify_page_type(f"{base}/phones", base), PageType.OTHER)
        for path in utility_paths:
            self.assertEqual(classify_page_type(f"{base}{path}", base), PageType.OTHER)

    def test_footer_and_utility_links_are_not_inferred_as_categories(self):
        base = "https://example.com"
        utility_paths = (
            "/about",
            "/contact",
            "/login",
            "/account",
            "/cart",
            "/checkout",
            "/search",
            "/blog",
            "/news",
            "/terms-and-conditions",
            "/account-help",
            "/blog-posts",
        )
        links = ["/tablets", *utility_paths]
        evidence = [
            HomepageLinkEvidence(
                href="/tablets",
                anchor_text="Tablets",
                in_category_navigation=True,
                in_footer=True,
            ),
            *[
                HomepageLinkEvidence(
                    href=path,
                    anchor_text=path.lstrip("/").title(),
                    in_primary_navigation=True,
                )
                for path in utility_paths
            ],
        ]

        selected, _, _ = discover_and_select_pages(
            base_url=base,
            extracted_links=links,
            homepage_link_evidence=evidence,
        )

        selected_types = dict(selected)
        self.assertNotIn(f"{base}/tablets", selected_types)
        for path in utility_paths:
            if path == "/about":
                self.assertEqual(selected_types[f"{base}{path}"], PageType.ABOUT)
            elif path == "/contact":
                self.assertEqual(selected_types[f"{base}{path}"], PageType.CONTACT)
            else:
                self.assertNotIn(f"{base}{path}", selected_types)

    def test_inferred_categories_keep_collection_quota_and_max_pages_order(self):
        base = "https://example.com"
        links = [
            "/phones",
            "/computers",
            "/tablets",
            "/products/item-a",
        ]
        evidence = [
            HomepageLinkEvidence(
                href=path,
                anchor_text=path.lstrip("/").replace("-", " ").title(),
                in_primary_navigation=True,
            )
            for path in ("/phones", "/computers", "/tablets")
        ]

        selected, _, skipped = discover_and_select_pages(
            base_url=base,
            extracted_links=links,
            max_pages=3,
            homepage_link_evidence=evidence,
        )

        self.assertEqual(
            selected,
            [
                (f"{base}/", PageType.HOMEPAGE),
                (f"{base}/computers", PageType.COLLECTION),
                (f"{base}/phones", PageType.COLLECTION),
            ],
        )
        skipped_by_url = {item["url"]: item["reason"] for item in skipped}
        self.assertIn("collection quota", skipped_by_url[f"{base}/tablets"])
        self.assertIn("max_pages", skipped_by_url[f"{base}/products/item-a"])

    def test_deterministic_page_selection_and_quotas(self):
        base = "https://example.com"
        links = [
            "/collections/shoes",
            "/collections/shirts",
            "/collections/hats",  # alphabetical order: hats, shirts, shoes -> selects hats & shirts, skips shoes
            "/products/item-b",
            "/products/item-a",
            "/products/item-c",  # alphabetical order: item-a, item-b, item-c -> selects item-a & item-b, skips item-c
            "/about",
            "/pages/about-us",  # 2nd about, should be skipped
            "/contact",
            "/terms",
            "https://cross-site.com/foo",  # cross origin, skipped
            "/collections/shoes?utm_source=ad",  # duplicate of /collections/shoes
        ]

        selected, discovered, skipped = discover_and_select_pages(
            base_url=base,
            extracted_links=links,
            max_pages=7,
        )

        selected_dict = {}
        for url, ptype in selected:
            selected_dict.setdefault(ptype, []).append(url)

        # Homepage is always selected
        self.assertEqual(len(selected_dict.get(PageType.HOMEPAGE, [])), 1)

        # Collections max 2
        collections = selected_dict.get(PageType.COLLECTION, [])
        self.assertEqual(len(collections), 2)
        # Deterministic sorting (alphabetical: hats, shirts)
        self.assertEqual(collections, ["https://example.com/collections/hats", "https://example.com/collections/shirts"])

        # Products max 2
        products = selected_dict.get(PageType.PRODUCT, [])
        self.assertEqual(len(products), 2)
        self.assertEqual(products, ["https://example.com/products/item-a", "https://example.com/products/item-b"])

        # About max 1
        abouts = selected_dict.get(PageType.ABOUT, [])
        self.assertEqual(len(abouts), 1)

        # Contact max 1
        contacts = selected_dict.get(PageType.CONTACT, [])
        self.assertEqual(len(contacts), 1)

        # Cross origin properly skipped
        skipped_reasons = [s["reason"] for s in skipped]
        self.assertTrue(any("same-site" in r for r in skipped_reasons))
        self.assertTrue(any("collection quota" in r for r in skipped_reasons))
        self.assertTrue(any("product quota" in r for r in skipped_reasons))

    def test_malformed_discovered_url_does_not_abort_selection(self):
        selected, discovered, skipped = discover_and_select_pages(
            base_url="https://example.com",
            extracted_links=["http://[::1", "/products/good"],
        )

        self.assertIn(
            ("https://example.com/products/good", PageType.PRODUCT), selected
        )
        self.assertIn("https://example.com/", discovered)
        self.assertTrue(
            any(
                item["url"] == "http://[::1"
                and "malformed" in item["reason"].lower()
                for item in skipped
            )
        )


if __name__ == "__main__":
    unittest.main()
