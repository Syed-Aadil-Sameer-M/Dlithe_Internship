# Developer 3 — Day 16: Signup & Offer Evidence Refinements

- **Branch:** `feature/dev3-scraper-detection`
- **Modules:** `scraper_detection/extraction/observation_extractor.py`, `scraper_detection/pipeline.py`
- **Test Suites:** `tests/test_d3_day16_signup_offer_evidence.py`, `tests/test_d3_day10_observation_mapping.py`, `tests/test_d3_day15_20_refinements.py`

---

## 1. Signup Evidence Rules (`has_email_popup`, `has_sms_optin`, `signup.popup`)

### Email Signup (`has_email_popup`)
- **Newsletter form observed (`newsletter_form == "observed"`):** Mapped to `EvidenceStatus.FOUND` (`0.85` with email input, `0.80` without separate `email_input`).
- **Email input + newsletter context (`email_input == "observed"` + positive non-negated `NEWSLETTER_KEYWORDS` in `observed_form_actions` / `observed_input_labels`):** Mapped to `EvidenceStatus.FOUND` (`0.80`).
- **Generic / unrelated contact email input (`email_input == "observed"` without newsletter context, or matching `NEWSLETTER_NEGATION_REGEX` such as `"no newsletter"`):** Preserved as `EvidenceStatus.UNVERIFIED` (`0.50`) — contact/checkout email inputs are not misrepresented as email marketing signup forms.
- **Database contract note:** `has_email_popup` currently represents all observed email/newsletter signup forms (inline, footer, or modal/popup) as documented by `D1DatabaseMapper` `metadata["email_popup_semantics"] = "all_email_signup_forms"`.

### SMS Signup (`has_sms_optin`)
- **Explicit SMS opt-in (`SMS_OPTIN_KEYWORDS` in non-negated `observed_form_actions` / `observed_input_labels`):** Mapped to `EvidenceStatus.FOUND` (`0.85` when `phone_input == "observed"`, `0.75` otherwise).
- **Phone input alone (`phone_input == "observed"` without explicit SMS marketing/consent text, or matching `SMS_NEGATION_REGEX`):** Preserved as `EvidenceStatus.UNVERIFIED` (`0.50`) — phone fields on contact/delivery forms never prove SMS opt-in.

### Popup vs. Inline / Footer Form Distinction (`signup.popup`)
- Inline and footer newsletter forms (`newsletter_form == "observed"`, `promotional_popup == "not_observed"`, `dialog_modal == "not_observed"`) set `has_email_popup = FOUND` while keeping internal `signup.popup = NOT_OBSERVED`.
- Modal/popup signup signals require `promotional_popup == "observed"` (`0.85`) OR `dialog_modal == "observed"` with non-cookie signup/promotional context (`0.80`).
- Pure cookie/GDPR consent banners (`COOKIE_CONTEXT_REGEX` without newsletter keywords) and unrelated dialogs (e.g., size guides) remain `signup.popup = NOT_OBSERVED`.

---

## 2. Discount & Offer Evidence Rules (`has_discount_offer`, `discount_text_sample`, `promotion.discount_code`)

- **Confirmed offers (`FOUND`):** Requires visible, concrete discount text (`DISCOUNT_OFFER_REGEX`, e.g., `"20% off your first order"`, `"$20 off"`, `"Free shipping on orders over $75"`) in promo DOM/label signals (`0.85`) or appropriate visible page evidence (`POPUP_BANNER_SELECTORS` announcement/popup/promo containers or non-catalog `visible_text`, `0.80`).
- **Actual text sample preservation:** Stores the concise verified snippet in `discount_text_sample` alongside `has_discount_offer = FOUND`.
- **Promo / coupon codes (`promotion.discount_code`):** Kept internal (`INTERNAL_OBSERVATION_FIELDS`), extracted only from explicit promo/coupon contexts (`DISCOUNT_CODE_EXPLICIT_REGEX`, `extra_signals`), filtering non-code words (`NONE`, `FREE`, `SAVE`, `ZIP code`, `error code`, etc.).
- **Expired & negated offers:**
  - Explicit negations (`DISCOUNT_NEGATION_REGEX`, `CODE_NEGATION_REGEX`, e.g., `"We never offer any discounts or promo codes"`, `"We do not offer free shipping"`, `"No free shipping"`) never match positive offers (`Not observed`).
  - Expired/ended offer text (`EXPIRED_OFFER_REGEX`: `"expired"`, `"ended"`, `"no longer valid"`, `"no longer active"`, `"no longer available"`) never emits active `FOUND`. When observed inside a popup or explicit promo slot (`extra_signals["discount_offer"|"promo_text"|"offer"]`), status becomes `Unverified` (`value=None`, `0.50`).
- **Ambiguous promo wording:** Vague promo claims without verified terms (`AMBIGUOUS_OFFER_REGEX` inside a popup or dedicated promo key) emit `Unverified` (`value=None`, `0.50`), whereas general merchandising text on normal pages emits `Not observed`.

---

## 3. Page-Level vs. Store-Wide Observation Semantics & Windows

- **`ObservationScope` (`ExtractedObservations.scope` -> `StoreExtractionResult.to_dict()["observation_scope"]`):**
  - Tracks `scope_type` (`"current_page"` for a single accessible page vs `"observed_pages"` for multi-page or partial bundles), `inspected_page_urls`, `inaccessible_page_urls`, `observation_windows`, `page_observations`, `coverage_complete`, and `exhaustive_absence_claimed` (always `False`).
  - **`page_observations`:** Retains a per-page dictionary (`source_url`, optional `page_type`, `observed_at`, `window_complete`, `has_email_popup`, `has_sms_optin`, `signup_popup`, `has_discount_offer`, `discount_text_sample`, `promotion_discount_code`) so observations found on page A (e.g., footer newsletter) or page B (e.g., collection promo) stay individually traceable and never turn into unsupported store-wide claims.
  - Aggregate positive fields retain the exact winning page's `source_url` and earliest observed UTC timestamp across the crawl.

---

## 4. Incomplete Observation Handling & Status Mapping

| Condition | Resulting Evidence Status | `ObservationScope` Effect |
|---|---|---|
| Accessible page + valid window + positive signal verified | `Found` (`"found"`) | Recorded on `page_observations`; exact `source_url` preserved. |
| Accessible page + complete window + signal absent | `Not observed` (`"not_observed"`) | Scoped only to inspected pages (`exhaustive_absence_claimed = False`). |
| `TriState.UNKNOWN`, `scroll_observation.window_complete == False`, incomplete `page_readiness`, `deadline_timeout`, `inspection_error`, `crawl_error`, or ambiguous/expired promo/phone-only | `Unverified` (`"unverified"`) | `window_complete = False`, `coverage_complete = False`. |
| `AccessState.UNAVAILABLE` OR `Accessible` with empty HTML, empty visible text, and `observation_metadata=None` | `Unavailable` (`"unavailable"`) | Recorded under `inaccessible_page_urls`, `coverage_complete = False`. |
| `AccessState.BLOCKED` | `Blocked` (`"blocked"`) | Preserved above `Unavailable`/`Error` in all-inaccessible bundles. |
| `AccessState.ERROR` | `Error` (`"error"`) | Recorded under `inaccessible_page_urls`, `coverage_complete = False`. |

---

## 5. Test Coverage & Remaining Limitations

- **Test Coverage:**
  - `tests/test_d3_day16_signup_offer_evidence.py`: Per-page provenance & `ObservationScope.page_observations`, all incomplete diagnostic states (`page_readiness`, `deadline_timeout`, `inspection_error`, `crawl_error`, `scroll_observation`), inline/footer vs modal/popup, SMS vs phone-only, contact forms, cookie/dialog filtering, newsletter/SMS negations, expired/ambiguous/negated/multi-page offers, and deserialized `CrawlBundle` JSON -> pipeline -> `D1DatabaseMapper`.
  - `tests/test_d3_day10_observation_mapping.py` & `tests/test_d3_day15_20_refinements.py`: Core Day 10 & Day 16 contracts.
- **Remaining Limitations:**
  - Dynamic observation relies on D2 browser inspection (`ObservationMetadata`) for visibility/popup/form-element detection; static HTML fixtures without D2 `ObservationMetadata` do not fabricate browser visibility and inspect only promo/announcement DOM selectors and visible text.
  - Shared team confirmation is still pending on whether `store_profiles.has_email_popup` remains `"all_email_signup_forms"` or should switch to `signup.popup` (`modal`-only popups).
  - Non-English discount/SMS/newsletter phrasings outside English regex patterns are conservatively not matched unless D2 `ObservationMetadata` explicitly flags `newsletter_form` / `promotional_popup`.
