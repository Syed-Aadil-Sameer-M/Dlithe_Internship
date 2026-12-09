
import { API_BASE_URL } from "../config";

const REQUEST_TIMEOUT = 15000;
const JOB_POLL_INTERVAL = 1000;
const JOB_POLL_TIMEOUT = 240000;
const TERMINAL_JOB_STATUSES = new Set([
  "succeeded",
  "blocked",
  "unavailable",
  "failed",
]);
const ACTIVE_JOB_STATUSES = new Set(["queued", "crawling", "processing"]);

export class ApiError extends Error {
  constructor(message, status = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function apiRequest(path, options = {}) {
  if (!API_BASE_URL) {
    throw new ApiError("API base URL is not configured.");
  }

  const controller = new AbortController();

  const timeoutId = setTimeout(() => {
    controller.abort();
  }, REQUEST_TIMEOUT);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...options.headers,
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
      throw new ApiError(
        `Request failed with status ${response.status}.`,
        response.status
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
  }
}

export async function pollResearchJob(
  jobId,
  onStatus = () => {},
  { intervalMs = JOB_POLL_INTERVAL, timeoutMs = JOB_POLL_TIMEOUT } = {}
) {
  if (
    typeof jobId !== "string" ||
    !jobId ||
    !Number.isFinite(intervalMs) ||
    intervalMs <= 0 ||
    !Number.isFinite(timeoutMs) ||
    timeoutMs <= 0
  ) {
    throw new ApiError("Research job polling parameters are invalid.");
  }
  const deadline = Date.now() + timeoutMs;

  while (Date.now() < deadline) {
    const job = await apiRequest(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
    if (!job || job.job_id !== jobId || typeof job.status !== "string") {
      throw new ApiError("Server returned an invalid research job status.");
    }

    if (TERMINAL_JOB_STATUSES.has(job.status)) {
      onStatus(job.status);
      return job;
    }
    if (!ACTIVE_JOB_STATUSES.has(job.status)) {
      throw new ApiError("Server returned an unsupported research job status.");
    }
    onStatus(job.status);

    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    await new Promise((resolve) => setTimeout(resolve, Math.min(intervalMs, remaining)));
  }

  throw new ApiError("Research job did not finish before the polling time limit.");
}
