/**
 * Store URL & Search Input Validation Utility
 *
 * Supports BOTH website URLs/domains and plain store names:
 * 1. Valid URLs & domains (e.g. "example.com", "nike.com", "https://www.nike.com")
 *    - Validates domain structure and normalizes domains without protocols to HTTPS.
 * 2. Plain store names (e.g. "Nike", "Amazon", "Flipkart", "Myntra", "H&M")
 *    - Accepted as store-name queries without converting to URLs or inventing fake URLs.
 * 3. Rejects empty/whitespace input.
 * 4. Rejects incomplete URL prefixes ("http://", "https://", "www", "www.") and malformed URLs.
 * 5. Rejects single-character incomplete inputs ("h").
 */

export const EMPTY_INPUT_ERROR = 'Please enter a store name or website URL.';
export const INVALID_URL_ERROR =
  'Please enter a valid store website URL or domain (e.g. example.com or https://store.example.com).';
export const INVALID_INPUT_ERROR = 'Please enter a valid store name or website URL.';

/**
 * Validates a store URL or domain string.
 *
 * @param {string} input - The raw input entered by the user.
 * @returns {{ isValid: boolean, error: string | null, normalizedUrl: string | null }}
 */
export function validateStoreUrl(input) {
  if (typeof input !== 'string') {
    return {
      isValid: false,
      error: EMPTY_INPUT_ERROR,
      normalizedUrl: null,
    };
  }

  const trimmed = input.trim();

  // 1. Reject empty or whitespace-only input
  if (!trimmed) {
    return {
      isValid: false,
      error: EMPTY_INPUT_ERROR,
      normalizedUrl: null,
    };
  }

  // 2. Reject strings containing unencoded whitespace
  if (/\s/.test(trimmed)) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // 3. Protocol inspection
  const hasProtocol = /^([a-zA-Z][a-zA-Z0-9+.-]*):/i.test(trimmed);

  if (hasProtocol) {
    // Only HTTP and HTTPS protocols are accepted
    if (!/^https?:\/\//i.test(trimmed)) {
      return {
        isValid: false,
        error: INVALID_URL_ERROR,
        normalizedUrl: null,
      };
    }
  }

  // 4. Construct URL for parsing and normalization
  const urlToParse = hasProtocol ? trimmed : `https://${trimmed}`;

  let parsed;
  try {
    parsed = new URL(urlToParse);
  } catch {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // Must have an HTTP or HTTPS protocol after parsing
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  const hostname = parsed.hostname;

  // 5. Hostname structure validation
  if (!hostname) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // Must not start or end with dot or hyphen
  if (hostname.startsWith('.') || hostname.endsWith('.') || hostname.startsWith('-') || hostname.endsWith('-')) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // Cannot contain consecutive dots
  if (hostname.includes('..')) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  const parts = hostname.split('.');

  // A valid domain must have at least 2 parts (e.g. "example.com")
  // Rejects "h", "hello", "www", "test", "localhost"
  if (parts.length < 2) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // Validate each hostname label
  const labelRegex = /^[a-zA-Z0-9]([a-zA-Z0-9-]*[a-zA-Z0-9])?$/;
  for (const part of parts) {
    if (!part || !labelRegex.test(part)) {
      return {
        isValid: false,
        error: INVALID_URL_ERROR,
        normalizedUrl: null,
      };
    }
  }

  // Validate the top-level domain (TLD) - last part
  // TLD must be at least 2 alphabetic characters (e.g. .com, .org, .co, .io, .store)
  // or internationalized punycode (e.g. xn--...)
  const tld = parts[parts.length - 1];
  const isValidTld = /^[a-zA-Z]{2,}$/.test(tld) || /^xn--[a-zA-Z0-9]+$/i.test(tld);
  if (!isValidTld) {
    return {
      isValid: false,
      error: INVALID_URL_ERROR,
      normalizedUrl: null,
    };
  }

  // Normalize: ensure lowercased hostname and prepend https:// if protocol was omitted
  const normalizedProtocol = parsed.protocol.toLowerCase();
  const normalizedHost = parsed.host.toLowerCase();
  const pathAndRest = trimmed
    .replace(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//i, '')
    .replace(/^[^/]+/, '');
  const normalizedUrl = `${normalizedProtocol}//${normalizedHost}${pathAndRest}`;

  return {
    isValid: true,
    error: null,
    normalizedUrl,
  };
}

/**
 * Validates search input supporting BOTH store names and website URLs.
 *
 * @param {string} input - Raw input from search bar.
 * @returns {{
 *   isValid: boolean,
 *   type: 'url' | 'store_name' | null,
 *   query: string,
 *   value: string | null,
 *   normalizedUrl: string | null,
 *   storeName: string | null,
 *   error: string | null
 * }}
 */
export function validateSearchInput(input) {
  if (typeof input !== 'string') {
    return {
      isValid: false,
      type: null,
      query: '',
      value: null,
      normalizedUrl: null,
      storeName: null,
      error: EMPTY_INPUT_ERROR,
    };
  }

  const trimmed = input.trim();

  // 1. Reject empty and whitespace-only input
  if (!trimmed) {
    return {
      isValid: false,
      type: null,
      query: '',
      value: null,
      normalizedUrl: null,
      storeName: null,
      error: EMPTY_INPUT_ERROR,
    };
  }

  // 2. Identify if the input looks like a website URL or domain
  const looksLikeUrl =
    /^[a-zA-Z][a-zA-Z0-9+.-]*:/i.test(trimmed) || // has protocol scheme (http:, https:, ftp:, etc.)
    /^\/\//.test(trimmed) || // protocol-relative //
    /^www(\.|$)/i.test(trimmed) || // starts with www or www.
    (!/\s/.test(trimmed) && trimmed.includes('.')) || // has a dot and no spaces (e.g. nike.com, example.org)
    (!/\s/.test(trimmed) && trimmed.includes('/')) || // has a slash and no spaces (e.g. nike.com/shoes)
    (!/\s/.test(trimmed) && /:\d+/.test(trimmed)); // has a port (e.g. example.com:8080)

  if (looksLikeUrl) {
    const urlValidation = validateStoreUrl(trimmed);
    if (urlValidation.isValid) {
      return {
        isValid: true,
        type: 'url',
        query: trimmed,
        value: urlValidation.normalizedUrl,
        normalizedUrl: urlValidation.normalizedUrl,
        storeName: null,
        error: null,
      };
    }
    return {
      isValid: false,
      type: 'url',
      query: trimmed,
      value: null,
      normalizedUrl: null,
      storeName: null,
      error: urlValidation.error || INVALID_URL_ERROR,
    };
  }

  // 3. Plain store name validation
  // Single-character strings (e.g. "h") are incomplete and rejected
  if (trimmed.length < 2) {
    return {
      isValid: false,
      type: 'store_name',
      query: trimmed,
      value: null,
      normalizedUrl: null,
      storeName: null,
      error: INVALID_INPUT_ERROR,
    };
  }

  // Must contain at least one letter or digit
  if (!/[\p{L}\p{N}]/u.test(trimmed)) {
    return {
      isValid: false,
      type: 'store_name',
      query: trimmed,
      value: null,
      normalizedUrl: null,
      storeName: null,
      error: INVALID_INPUT_ERROR,
    };
  }

  // Valid plain store name (e.g. "Nike", "Amazon", "Flipkart", "Myntra", "H&M", "Levi's")
  // Do NOT convert store names into URLs or invent a URL!
  return {
    isValid: true,
    type: 'store_name',
    query: trimmed,
    value: trimmed,
    normalizedUrl: null,
    storeName: trimmed,
    error: null,
  };
}
