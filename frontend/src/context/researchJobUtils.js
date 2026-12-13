export const POLL_INTERVAL_MS = 1500;
export const MAX_POLL_ATTEMPTS = 40;

/**
 * Normalizes backend job status strings to canonical frontend state keys.
 */
export function normalizeJobStatus(rawStatus) {
  if (!rawStatus) return 'processing';
  const s = String(rawStatus).trim().toLowerCase();

  switch (s) {
    case 'validating':
      return 'validating';
    case 'queued':
    case 'pending':
    case 'accepted':
      return 'queued';
    case 'crawling':
    case 'running':
    case 'in_progress':
    case 'fetching':
      return 'crawling';
    case 'processing':
    case 'extracting':
    case 'analyzing':
    case 'scoring':
      return 'processing';
    case 'succeeded':
    case 'completed':
    case 'done':
    case 'found':
      return 'succeeded';
    case 'blocked':
      return 'blocked';
    case 'unavailable':
      return 'unavailable';
    case 'failed':
    case 'error':
      return 'failed';
    default:
      return 'processing';
  }
}

/**
 * Extracts a StoreExtractionResult payload from either a direct research response
 * or a completed job status wrapper.
 */
export function extractPayloadFromResponse(responseData) {
  if (!responseData || typeof responseData !== 'object') return null;
  if (responseData.result && typeof responseData.result === 'object') {
    return responseData.result;
  }
  if (responseData.profile && typeof responseData.profile === 'object') {
    return responseData.profile;
  }
  if (
    responseData.store ||
    responseData.products ||
    responseData.evidence_records ||
    responseData.base_url
  ) {
    return responseData;
  }
  return null;
}
