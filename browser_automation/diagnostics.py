"""Diagnostics and operational metrics recording for Crawl sessions.

Tracks timing breakdowns, page state distributions, retry counts, and error causes
without mutating or polluting CrawlBundle or public interfaces.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import time
from typing import Any


@dataclass
class PageTiming:
    url: str
    page_type: str
    navigation_duration_ms: float = 0.0
    settle_duration_ms: float = 0.0
    inspection_duration_ms: float = 0.0
    total_duration_ms: float = 0.0
    retries_count: int = 0
    http_status: int | None = None
    access_state: str = "UNKNOWN"
    access_reason: str | None = None
    error_message: str | None = None


@dataclass
class CrawlDiagnostics:
    base_url: str = ""
    start_time_iso: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    end_time_iso: str = ""
    start_monotonic: float = field(default_factory=time.monotonic)
    end_monotonic: float = 0.0
    total_duration_seconds: float = 0.0

    # Stage durations
    robots_fetch_duration_ms: float = 0.0
    discovery_duration_ms: float = 0.0
    total_navigation_duration_ms: float = 0.0
    total_inspection_duration_ms: float = 0.0

    # URL counters
    total_discovered: int = 0
    total_selected: int = 0
    total_visited: int = 0
    total_skipped: int = 0
    total_blocked: int = 0
    total_failed: int = 0

    # Detailed page timings
    page_timings: list[PageTiming] = field(default_factory=list)

    # Retries and errors
    total_retries: int = 0
    failure_reasons: dict[str, int] = field(default_factory=dict)
    skip_reasons: dict[str, int] = field(default_factory=dict)
    access_state_distribution: dict[str, int] = field(default_factory=dict)

    def record_page_timing(self, timing: PageTiming) -> None:
        self.page_timings.append(timing)
        self.total_navigation_duration_ms += timing.navigation_duration_ms
        self.total_inspection_duration_ms += timing.inspection_duration_ms
        self.total_retries += timing.retries_count

        state = timing.access_state
        self.access_state_distribution[state] = (
            self.access_state_distribution.get(state, 0) + 1
        )

        if timing.error_message:
            self.record_failure(timing.error_message)
        elif timing.access_reason and state in ("BLOCKED", "ERROR", "UNAVAILABLE"):
            self.record_failure(timing.access_reason)

    def record_failure(self, reason: str) -> None:
        self.failure_reasons[reason] = self.failure_reasons.get(reason, 0) + 1

    def record_skip(self, reason: str) -> None:
        self.total_skipped += 1
        self.skip_reasons[reason] = self.skip_reasons.get(reason, 0) + 1

    def finalize(
        self,
        discovered_count: int,
        selected_count: int,
        visited_count: int,
        blocked_count: int,
        failed_count: int,
    ) -> None:
        self.end_monotonic = time.monotonic()
        self.end_time_iso = datetime.now(timezone.utc).isoformat()
        self.total_duration_seconds = max(0.0, self.end_monotonic - self.start_monotonic)
        self.total_discovered = discovered_count
        self.total_selected = selected_count
        self.total_visited = visited_count
        self.total_blocked = blocked_count
        self.total_failed = failed_count

    def to_dict(self) -> dict[str, Any]:
        """Convert diagnostic telemetry to a serializable dictionary for metrics or logging."""
        return {
            "base_url": self.base_url,
            "start_time": self.start_time_iso,
            "end_time": self.end_time_iso,
            "total_duration_seconds": round(self.total_duration_seconds, 3),
            "stages": {
                "robots_fetch_ms": round(self.robots_fetch_duration_ms, 2),
                "discovery_ms": round(self.discovery_duration_ms, 2),
                "total_navigation_ms": round(self.total_navigation_duration_ms, 2),
                "total_inspection_ms": round(self.total_inspection_duration_ms, 2),
            },
            "counts": {
                "discovered": self.total_discovered,
                "selected": self.total_selected,
                "visited": self.total_visited,
                "skipped": self.total_skipped,
                "blocked": self.total_blocked,
                "failed": self.total_failed,
                "retries": self.total_retries,
            },
            "access_states": dict(self.access_state_distribution),
            "failure_reasons": dict(self.failure_reasons),
            "skip_reasons": dict(self.skip_reasons),
            "pages": [
                {
                    "url": pt.url,
                    "page_type": pt.page_type,
                    "navigation_ms": round(pt.navigation_duration_ms, 2),
                    "settle_ms": round(pt.settle_duration_ms, 2),
                    "inspection_ms": round(pt.inspection_duration_ms, 2),
                    "total_ms": round(pt.total_duration_ms, 2),
                    "retries": pt.retries_count,
                    "http_status": pt.http_status,
                    "access_state": pt.access_state,
                    "access_reason": pt.access_reason,
                    "error_message": pt.error_message,
                }
                for pt in self.page_timings
            ],
        }
