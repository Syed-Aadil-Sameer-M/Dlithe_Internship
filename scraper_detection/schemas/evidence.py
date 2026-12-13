import math
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from urllib.parse import urlparse


class EvidenceStatus(str, Enum):
    FOUND = "Found"
    NOT_OBSERVED = "Not observed"
    UNAVAILABLE = "Unavailable"
    UNVERIFIED = "Unverified"
    BLOCKED = "Blocked"
    ERROR = "Error"

    # Deprecated alias pointing to canonical "Not observed"
    NOT_FOUND = "Not observed"


class EvidenceMethod(str, Enum):
    JSON_LD = "json_ld"
    DOM = "dom"
    REGEX = "regex"
    META = "meta"
    URL = "url"


@dataclass
class EvidenceRecord:
    field: str
    value: Any
    status: EvidenceStatus
    source_url: str
    observed_at: datetime
    method: EvidenceMethod
    confidence: float

    def __post_init__(self):
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)):
            raise ValueError("Confidence must be between 0.0 and 1.0")
        if not math.isfinite(self.confidence) or not 0.0 <= self.confidence <= 1.0:
            raise ValueError("Confidence must be between 0.0 and 1.0")


def map_access_state(access_state: Any) -> EvidenceStatus | None:
    """Map a D2 AccessState or string to an EvidenceStatus for non-accessible pages.

    Returns:
        EvidenceStatus.BLOCKED, EvidenceStatus.UNAVAILABLE, or EvidenceStatus.ERROR
        if the page access was not accessible.
        Returns None if the page is Accessible (indicating normal extraction should proceed).
    """
    if access_state is None:
        return None

    if isinstance(access_state, Enum):
        val = access_state.value
    else:
        val = str(access_state)

    normalized = val.strip().lower()

    if normalized == "accessible":
        return None
    elif normalized == "blocked":
        return EvidenceStatus.BLOCKED
    elif normalized == "unavailable":
        return EvidenceStatus.UNAVAILABLE
    elif normalized == "error":
        return EvidenceStatus.ERROR
    else:
        return EvidenceStatus.UNAVAILABLE


def parse_iso_timestamp(ts: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp string or datetime object safely into a UTC datetime.

    Returns None if ts is missing, empty, or cannot be parsed.
    """
    if ts is None:
        return None
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    if isinstance(ts, str):
        cleaned = ts.strip()
        if not cleaned:
            return None
        try:
            dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            else:
                dt = dt.astimezone(timezone.utc)
            return dt
        except (ValueError, TypeError):
            return None
    return None


def parse_http_url(raw_url: Any) -> tuple[str, str] | None:
    """Validate an HTTP/HTTPS URL and return (cleaned_url, normalized_host), or None."""
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not parsed.netloc or parsed.username is not None or parsed.password is not None:
        return None
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or "/" in hostname or "@" in hostname or any(ch.isspace() for ch in hostname):
        return None
    try:
        hostname.encode("idna").decode("ascii")
    except UnicodeError:
        return None
    return cleaned, hostname


def confidence_to_tier(confidence: float) -> str:
    """Map numeric confidence (0.0-1.0) to DB tier ('high', 'medium', 'low')."""
    if confidence >= 0.80:
        return "high"
    if confidence >= 0.65:
        return "medium"
    return "low"


def status_to_db_value(status: EvidenceStatus | str | None) -> str:
    """Convert EvidenceStatus to lowercase DB CHECK-constraint string."""
    if status is None:
        return "not_observed"
    raw = status.value if isinstance(status, Enum) else str(status)
    normalized = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if normalized == "not_found":
        return "not_observed"
    return normalized


@dataclass(frozen=True)
class DetectedTechnologyRecord:
    """DB-compatible detected technology record matching `detected_technologies` table."""

    category: str
    name: str
    confidence: str
    evidence: str
    source_url: str

    def __post_init__(self) -> None:
        if self.confidence not in ("high", "medium", "low"):
            raise ValueError("confidence must be 'high', 'medium', or 'low'")

    def to_dict(self) -> dict[str, str]:
        return {
            "category": self.category,
            "name": self.name,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "source_url": self.source_url,
        }


@dataclass(frozen=True)
class SocialLinkRecord:
    """DB-compatible social profile record matching `social_links` table."""

    platform: str
    url: str
    follower_count: int | None
    source_url: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "url": self.url,
            "follower_count": self.follower_count,
            "source_url": self.source_url,
        }




# Sample evidence records for testing the contract

sample_product_title = EvidenceRecord(
    field="product.title",
    value="Example Product",
    status=EvidenceStatus.FOUND,
    source_url="https://example.com/product/example-product",
    observed_at=datetime.now(timezone.utc),
    method=EvidenceMethod.JSON_LD,
    confidence=1.0,
)

sample_product_price = EvidenceRecord(
    field="product.price",
    value=999.00,
    status=EvidenceStatus.FOUND,
    source_url="https://example.com/product/example-product",
    observed_at=datetime.now(timezone.utc),
    method=EvidenceMethod.JSON_LD,
    confidence=1.0,
)

sample_product_currency = EvidenceRecord(
    field="product.currency",
    value="INR",
    status=EvidenceStatus.FOUND,
    source_url="https://example.com/product/example-product",
    observed_at=datetime.now(timezone.utc),
    method=EvidenceMethod.JSON_LD,
    confidence=1.0,
)

sample_product_missing = EvidenceRecord(
    field="product.description",
    value=None,
    status=EvidenceStatus.NOT_OBSERVED,
    source_url="https://example.com/product/example-product",
    observed_at=datetime.now(timezone.utc),
    method=EvidenceMethod.DOM,
    confidence=1.0,
)