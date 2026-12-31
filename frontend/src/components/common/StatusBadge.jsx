/**
 * Maps status and availability strings to distinct badge CSS classes:
 * Canonical statuses (D3 / DEV5 Contract):
 * - Found: Green (badge--found)
 * - Not observed: Neutral slate / muted (badge--not-observed)
 * - Unavailable: Cool gray / dashed outline (badge--unavailable)
 * - Unverified: Amber / caution (badge--unverified)
 * - Blocked: Rose / Red-orange (badge--blocked)
 * - Error: Deep crimson (badge--error)
 *
 * Backward-compatibility aliases and variants:
 * - NOT_FOUND / not_found: alias for Not observed
 * - InStock / Available / Succeeded: badge--found
 * - OutOfStock: badge--unavailable
 * - Unsupported / Preorder: badge--unverified
 * - Failed: badge--error
 */
function getStatusClass(status) {
  if (!status) return 'badge--not-observed';

  const normalized = String(status).trim().toLowerCase().replace(/[\s-]+/g, '_');

  switch (normalized) {
    case 'found':
    case 'succeeded':
    case 'instock':
    case 'available':
      return 'badge--found';
    case 'not_observed':
    case 'not_found':
      return 'badge--not-observed';
    case 'unavailable':
    case 'outofstock':
      return 'badge--unavailable';
    case 'unverified':
    case 'unsupported':
    case 'preorder':
      return 'badge--unverified';
    case 'blocked':
      return 'badge--blocked';
    case 'error':
    case 'failed':
      return 'badge--error';
    default:
      return 'badge--not-observed';
  }
}

/**
 * Resolves the canonical human-readable label for a given status string.
 * Supports NOT_FOUND as a backward-compatible alias for "Not observed".
 */
function resolveCanonicalLabel(status) {
  if (!status) return 'Not observed';

  const normalized = String(status).trim().toLowerCase().replace(/[\s-]+/g, '_');

  switch (normalized) {
    case 'found':
      return 'Found';
    case 'not_observed':
    case 'not_found':
      return 'Not observed';
    case 'unavailable':
      return 'Unavailable';
    case 'unverified':
      return 'Unverified';
    case 'blocked':
      return 'Blocked';
    case 'error':
      return 'Error';
    default:
      // Preserves existing specific status labels (e.g. "Succeeded", "InStock", "OutOfStock", "Queued", etc.)
      return String(status).trim();
  }
}

/**
 * Reusable component ensuring status meanings remain distinct across the UI.
 */
export default function StatusBadge({ status, label }) {
  const displayLabel = label || resolveCanonicalLabel(status);
  const badgeClass = getStatusClass(status);

  return (
    <span className={`badge ${badgeClass}`} title={`Status: ${displayLabel}`}>
      {displayLabel}
    </span>
  );
}
