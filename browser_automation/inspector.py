"""Dynamic DOM inspection on publicly rendered DOM.

Inspects newsletter forms, email/phone inputs, dialogs, modals, popups, and script URLs.
Enforces strict visibility, non-invasive observation:
- Never submits forms.
- Never collects entered input values.
- Never clicks accept, reject, close or dismiss controls.
- Hard maximum of 2 scroll attempts.
- Distinguishes OBSERVED, NOT_OBSERVED, and UNKNOWN via TriState.
"""

from dataclasses import replace
import re
from typing import Any
from playwright.async_api import Page

from browser_automation.bundle import ObservationMetadata, TriState
from browser_automation.logging import logger


NEWSLETTER_FORM_KEYWORDS = re.compile(
    r"newsletter|subscribe|sign up for updates|mailing list|get updates|join our club|stay in touch",
    re.I,
)
PHONE_FIELD_KEYWORDS = re.compile(r"phone|mobile|sms", re.I)
PROMOTION_KEYWORDS = re.compile(
    r"\b(?:sale|discount|offer|deal|promo|newsletter|subscribe)\b|\boff\b",
    re.I,
)

OBSERVATION_FIELDS = (
    "newsletter_form",
    "email_input",
    "phone_input",
    "promotional_popup",
    "dialog_modal",
    "cookie_banner",
)


async def _is_visible(element: Any) -> bool | None:
    """Check if an element is genuinely visible to the user."""
    try:
        return await element.is_visible()
    except Exception as e:
        logger.debug("Could not determine element visibility: %s", e)
        return None


def _merge_visibility(state: TriState, visible: bool | None) -> TriState:
    if visible is True:
        return TriState.OBSERVED
    if visible is None and state == TriState.NOT_OBSERVED:
        return TriState.UNKNOWN
    return state


async def wait_for_dom_readiness(page: Page, timeout_ms: int = 1000) -> bool:
    """Bounded, safe wait for document readiness without relying on network idle or blocking."""
    try:
        await page.wait_for_function(
            "document.readyState === 'complete' || document.readyState === 'interactive'",
            timeout=timeout_ms,
        )
        return True
    except Exception:
        return False


async def _inspect_dynamic_signals(page: Page) -> ObservationMetadata:
    # State containers
    email_input = TriState.NOT_OBSERVED
    phone_input = TriState.NOT_OBSERVED
    newsletter_form = TriState.NOT_OBSERVED
    dialog_modal = TriState.NOT_OBSERVED
    promotional_popup = TriState.NOT_OBSERVED
    cookie_banner = TriState.NOT_OBSERVED

    observed_labels: list[str] = []
    observed_actions: list[str] = []

    try:
        # 1. Email and Phone inputs: MUST be visible
        inputs = await page.query_selector_all("input")
        for inp in inputs:
            visibility = await _is_visible(inp)
            if visibility is False:
                continue

            inp_type = (await inp.get_attribute("type") or "text").lower()
            name = (await inp.get_attribute("name") or "").lower()
            placeholder = (await inp.get_attribute("placeholder") or "").lower()
            aria_label = (await inp.get_attribute("aria-label") or "").lower()
            label_text = await inp.evaluate(
                "(element) => Array.from(element.labels || []).map((label) => label.innerText).join(' ')"
            )
            input_context = f"{name} {placeholder} {aria_label} {label_text}".lower()

            # Email check
            if inp_type == "email" or "email" in input_context:
                email_input = _merge_visibility(email_input, visibility)

            # Phone check
            if inp_type == "tel" or PHONE_FIELD_KEYWORDS.search(input_context):
                phone_input = _merge_visibility(phone_input, visibility)

        # 2. Forms: Check visible forms with inputs for newsletter context
        forms = await page.query_selector_all("form")
        for form in forms:
            visibility = await _is_visible(form)
            if visibility is False:
                continue

            action = await form.get_attribute("action")
            if visibility is True and action:
                observed_actions.append(action.strip())
            form_text = await form.inner_text()
            form_context = [form_text, action or ""]
            for attribute in ("aria-label", "name", "id", "class"):
                value = await form.get_attribute(attribute)
                if value:
                    form_context.append(value)

            if NEWSLETTER_FORM_KEYWORDS.search(" ".join(form_context)):
                if visibility is None:
                    newsletter_form = _merge_visibility(
                        newsletter_form, visibility
                    )
                    continue

                # Verify it has an input
                form_inputs = await form.query_selector_all("input")
                has_visible_input = False
                has_unknown_input_visibility = False
                for fi in form_inputs:
                    input_visibility = await _is_visible(fi)
                    if input_visibility is True:
                        has_visible_input = True
                        break
                    if input_visibility is None:
                        has_unknown_input_visibility = True
                if has_visible_input:
                    newsletter_form = TriState.OBSERVED
                elif has_unknown_input_visibility:
                    newsletter_form = _merge_visibility(
                        newsletter_form, None
                    )

        # 3. Sample visible labels (read-only label text, NEVER reading entered input values)
        labels = await page.query_selector_all("label")
        for lbl in labels:
            if await _is_visible(lbl) is not True:
                continue
            text = (await lbl.inner_text()).strip()
            if text and text[:60] not in observed_labels:
                observed_labels.append(text[:60])
            if len(observed_labels) >= 20:
                break

        # Prefer dialog semantics; use class selectors only as a fallback.
        dialog_elements = await page.query_selector_all(
            "dialog, [role='dialog'], [role='alertdialog'], [aria-modal='true']"
        )
        for dlg in dialog_elements:
            visibility = await _is_visible(dlg)
            dialog_modal = _merge_visibility(dialog_modal, visibility)
            if visibility is None:
                promotional_popup = _merge_visibility(
                    promotional_popup, None
                )
                continue
            if visibility is False:
                continue
            dlg_text = await dlg.inner_text()
            dlg_label = await dlg.get_attribute("aria-label") or ""
            if PROMOTION_KEYWORDS.search(f"{dlg_text} {dlg_label}"):
                promotional_popup = TriState.OBSERVED
        fallback_dialogs = await page.query_selector_all(".modal, .popup")
        for dlg in fallback_dialogs:
            visibility = await _is_visible(dlg)
            dialog_modal = _merge_visibility(dialog_modal, visibility)
            if visibility is None:
                promotional_popup = _merge_visibility(
                    promotional_popup, None
                )
                continue
            if visibility is False:
                continue
            dlg_text = await dlg.inner_text()
            dlg_label = await dlg.get_attribute("aria-label") or ""
            if PROMOTION_KEYWORDS.search(f"{dlg_text} {dlg_label}"):
                promotional_popup = TriState.OBSERVED

        # Semantic labels take precedence over fragile class and ID conventions.
        semantic_promos = await page.query_selector_all(
            "[aria-label*='discount' i], [aria-label*='offer' i], [aria-label*='promo' i]"
        )
        for pop in semantic_promos:
            visibility = await _is_visible(pop)
            promotional_popup = _merge_visibility(
                promotional_popup, visibility
            )
            if visibility is True:
                break
        if promotional_popup != TriState.OBSERVED:
            popup_elements = await page.query_selector_all(
                ".popup, [class*='popup' i], [class*='promo' i], "
                "[id*='popup' i], [id*='promo' i]"
            )
            for pop in popup_elements:
                visibility = await _is_visible(pop)
                promotional_popup = _merge_visibility(
                    promotional_popup, visibility
                )
                if visibility is True:
                    break

        # 5. Cookie / Consent banner detection (DO NOT click accept/reject/dismiss)
        cookie_elements = await page.query_selector_all("[id*='cookie' i], [class*='cookie' i], [id*='consent' i], [class*='consent' i], [aria-label*='cookie' i], [aria-label*='consent' i]")
        for ce in cookie_elements:
            visibility = await _is_visible(ce)
            cookie_banner = _merge_visibility(cookie_banner, visibility)
            if visibility is True:
                break

    except Exception as e:
        logger.warning(f"Error during dynamic DOM inspection: {e}")
        return ObservationMetadata(
            newsletter_form=TriState.UNKNOWN,
            email_input=TriState.UNKNOWN,
            phone_input=TriState.UNKNOWN,
            promotional_popup=TriState.UNKNOWN,
            dialog_modal=TriState.UNKNOWN,
            cookie_banner=TriState.UNKNOWN,
            observed_form_actions=[],
            observed_input_labels=[],
            extra_signals={"inspection_error": str(e)},
        )

    return ObservationMetadata(
        newsletter_form=newsletter_form,
        email_input=email_input,
        phone_input=phone_input,
        promotional_popup=promotional_popup,
        dialog_modal=dialog_modal,
        cookie_banner=cookie_banner,
        observed_form_actions=sorted(list(set(observed_actions)))[:10],
        observed_input_labels=observed_labels[:20],
        extra_signals={},
    )


def _scroll_observation_states(
    initial: ObservationMetadata,
    final: ObservationMetadata,
    window_complete: bool,
) -> dict[str, str]:
    states: dict[str, str] = {}
    for field in OBSERVATION_FIELDS:
        before = getattr(initial, field)
        after = getattr(final, field)
        if before == TriState.OBSERVED:
            states[field] = "observed_before_scroll"
        elif after == TriState.OBSERVED and before == TriState.NOT_OBSERVED:
            states[field] = "observed_after_scroll"
        elif after == TriState.OBSERVED:
            states[field] = "observed_during_window"
        elif before == TriState.UNKNOWN or after == TriState.UNKNOWN:
            states[field] = "unknown"
        elif not window_complete:
            states[field] = "unknown"
        else:
            states[field] = "not_observed_within_window"
    return states


async def inspect_page_dom(
    page: Page, max_scroll_attempts: int = 2
) -> tuple[ObservationMetadata, list[str]]:
    """Inspect visible DOM signals before and after bounded scrolling.

    Returns the final observations, per-signal timing states, and script URLs.
    """
    scroll_attempts = min(max(0, max_scroll_attempts), 2)
    script_urls: list[str] = []

    try:
        script_elements = await page.query_selector_all("script[src]")
        for elem in script_elements:
            try:
                src = await elem.get_attribute("src")
                if src and src.strip():
                    script_urls.append(src.strip())
            except Exception:
                pass
    except Exception as e:
        logger.debug(f"Non-fatal error reading script URLs: {e}")

    initial_observation = await _inspect_dynamic_signals(page)
    performed_scrolls = 0
    completed_rechecks = 0
    for attempt in range(scroll_attempts):
        try:
            await page.evaluate("window.scrollBy(0, window.innerHeight * 0.75);")
            performed_scrolls += 1
            await page.wait_for_timeout(250)
            completed_rechecks += 1
        except Exception as e:
            logger.debug(f"Scroll attempt {attempt + 1} failed: {e}")
            break

    final_observation = await _inspect_dynamic_signals(page)
    window_complete = completed_rechecks == scroll_attempts
    if not window_complete:
        incomplete_updates = {
            field: TriState.UNKNOWN
            for field in OBSERVATION_FIELDS
            if getattr(final_observation, field) == TriState.NOT_OBSERVED
        }
        if incomplete_updates:
            final_observation = replace(final_observation, **incomplete_updates)

    return (
        replace(
            final_observation,
            extra_signals={
                **final_observation.extra_signals,
                "scroll_observation": {
                    "scroll_attempts": performed_scrolls,
                    "rechecks_completed": completed_rechecks,
                    "recheck_delay_ms": 250,
                    "window_complete": window_complete,
                    "signals": _scroll_observation_states(
                        initial_observation,
                        final_observation,
                        window_complete,
                    ),
                },
            },
        ),
        sorted(set(script_urls)),
    )
