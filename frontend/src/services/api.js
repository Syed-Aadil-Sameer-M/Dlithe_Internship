
import { API_BASE_URL } from "../config";

const DEFAULT_REQUEST_TIMEOUT = 15000;

export const TERMINAL_JOB_STATUSES = new Set([
  "succeeded",
  "blocked",
  "unavailable",
  "failed",
]);

export class ApiError extends Error {
  constructor(message, status = null, detail = null, data = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.data = data;
  }
}

/**
 * Central fetch client with configurable timeout, external AbortSignal support,
 * safe JSON parsing, and normalized ApiError handling.
 */
export async function apiRequest(path, options = {}) {
  if (!API_BASE_URL) {
    throw new ApiError("API base URL is not configured.");
  }

  const { timeoutMs = DEFAULT_REQUEST_TIMEOUT, signal: externalSignal, ...fetchOptions } = options;
  const controller = new AbortController();

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timeoutId = setTimeout(() => {
    controller.abort();
  }, timeoutMs);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...fetchOptions,
      headers: {
        "Content-Type": "application/json",
        ...fetchOptions.headers,
      },
      signal: controller.signal,
    });

    const responseText = await response.text();

    let data = null;

    if (responseText) {
      try {
        data = JSON.parse(responseText);
      } catch {
        throw new ApiError("Server returned an invalid JSON response.");
      }
    }

    if (!response.ok) {
      const serverDetail =
        data?.detail ||
        data?.error?.message ||
        data?.message ||
        null;
      throw new ApiError(
        `Request failed with status ${response.status}.`,
        response.status,
        typeof serverDetail === "string" ? serverDetail : null,
        data
      );
    }

    return data;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    if (error.name === "AbortError") {
      throw new ApiError("Request timed out. Please try again.");
    }

    throw new ApiError("Unable to connect to the server.");
  } finally {
    clearTimeout(timeoutId);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}

/**
 * Submit a store URL or store name to the agreed D1 research endpoint.
 * Request schema: { target: string }
 */
export async function submitResearch(target, options = {}) {
  return apiRequest("/api/v1/research", {
    method: "POST",
    body: JSON.stringify({ target }),
    ...options,
  });
}

/**
 * Poll the agreed D1 job status endpoint for a retained job ID.
 */
export async function fetchJobStatus(jobId, options = {}) {
  if (!jobId) {
    throw new ApiError("Job ID is required to check job status.");
  }
  return apiRequest(`/api/v1/jobs/${encodeURIComponent(jobId)}`, {
    method: "GET",
    ...options,
  });
}
