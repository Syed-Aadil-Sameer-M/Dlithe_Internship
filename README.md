# Dlithe_Internship

## Browser automation: rendered-page readiness

`SafeCrawler` waits for `DOMContentLoaded`, then applies a short bounded settling
delay before capturing rendered HTML. This gives commerce pages time to render
late product, offer, and storefront UI without waiting indefinitely for analytics
or other network activity. The selected readiness strategy and observed wait
duration are recorded in each page's `observation_metadata.extra_signals`.

Configure the delay with `CrawlPolicy(post_load_settle_seconds=0.25)`. It defaults
to 0.25 seconds, accepts zero to disable the extra wait, and is capped at two
seconds. The wait is limited by the remaining crawl deadline; deadline expiry is
reported as an unavailable page. This is a bounded capture window, not a guarantee
that a page has finished all asynchronous work.

After capture, DOM inspection compares visible signals before and after the
configured bounded scroll checks (`CrawlPolicy.max_scroll_attempts`, hard-capped
at two). Per-signal states are recorded in
`observation_metadata.extra_signals.scroll_observation.signals`, distinguishing
`observed_before_scroll`, `observed_after_scroll`,
`not_observed_within_window`, and `unknown`. “Not observed” is not proof of
absence. The same object reports performed scrolls, completed rechecks, and
whether the observation window completed. Email/phone fields and offer/dialog
markers prefer semantic labels and ARIA attributes; class and ID heuristics are
fallbacks. The crawler never reads entered input values, submits forms, or
accepts/rejects/dismisses consent. The readiness wait and DOM inspection do not
bypass the crawler's robots, URL-guard, redirect, deadline, or response-size
policies.

## Browser automation: retries and request pacing

Navigation retries are bounded by `CrawlPolicy.max_retries` (two retries by
default) and the total crawl deadline. HTTP 408, 429, and selected transient
server responses (500, 502, 503, and 504) may be retried with jittered
exponential backoff. A valid `Retry-After` value in seconds or HTTP-date format
takes precedence and is never shortened. If its wait exceeds the permitted
`max_retry_delay_seconds` (30 seconds by default) or the remaining crawl
deadline, the retry is skipped and the current response outcome is retained.
`retry_backoff_base_seconds` defaults to one second. Permanent client errors,
CAPTCHA/bot challenges, and explicit access denials are not retried.

Requests are paced per normalized origin using `polite_delay_seconds` (one
second by default). A valid `Retry-After` is added to origin pacing only when
the retry is eligible and its finite wait fits both the configured retry cap
and remaining crawl deadline. A skipped retry does not leave an oversized
delay in shared pacing state, so later selected pages and crawls are not
blocked by that delay. Unrelated origins have independent pacing state.
Robots.txt retrieval is not retried and retains its configured fail-closed
behavior.

## Browser automation: response-size limits

`CrawlPolicy.max_response_size_bytes` defaults to 5 MiB and accepts integer
limits from 1 KiB through 100 MiB. For the main document, a valid declared
`Content-Length` over the limit is rejected after `page.goto()` returns but
before a transient-status retry or rendered-content inspection. Rendered HTML
is also measured in UTF-8 bytes after `page.content()`; content exactly at the
limit is accepted, and oversized HTML is not stored in the returned
`CrawlRecord`. Robots.txt declared length is checked, and its body is measured
after Playwright returns the buffered body. Browser subresources are not
individually subject to this size limit. Response-size errors are recorded as
page errors without discarding successful records from other pages.

This is not strict streaming protection. `page.goto()` completes navigation
before Python can inspect its response headers, and Playwright's `page.content()`
returns the complete rendered DOM before its actual size can be measured.
Robots retrieval likewise uses Playwright's buffered API request. These checks
prevent oversized HTML from being retained as a valid crawl record and catch
missing or misleading lengths in rendered output, but they do not cap peak
browser/Python memory or network transfer for those bodies.
