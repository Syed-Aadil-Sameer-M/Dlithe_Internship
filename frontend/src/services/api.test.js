import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { apiRequest, ApiError, pollResearchJob } from './api.js';

// Mock the config module to simulate an active API base URL
vi.mock('../config', () => ({
  API_BASE_URL: 'https://api.example.com',
  isApiConfigured: true,
}));

describe('API Client (apiRequest & ApiError)', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('normalizes custom errors into ApiError instances with name and status', () => {
    const errorWithStatus = new ApiError('Not found', 404);
    expect(errorWithStatus).toBeInstanceOf(Error);
    expect(errorWithStatus).toBeInstanceOf(ApiError);
    expect(errorWithStatus.name).toBe('ApiError');
    expect(errorWithStatus.message).toBe('Not found');
    expect(errorWithStatus.status).toBe(404);

    const errorWithoutStatus = new ApiError('General error');
    expect(errorWithoutStatus.status).toBeNull();
  });

  it('successfully returns parsed JSON data on 200 OK responses', async () => {
    const mockData = { id: 'run_123', status: 'succeeded', store: { name: 'Test Store' } };

    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(mockData),
    });

    const result = await apiRequest('/api/v1/research', {
      method: 'POST',
      body: JSON.stringify({ target: 'example.com' }),
    });

    expect(result).toEqual(mockData);
    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(global.fetch).toHaveBeenCalledWith(
      'https://api.example.com/api/v1/research',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({
          'Content-Type': 'application/json',
        }),
      })
    );
  });

  it('handles empty response bodies cleanly without failing JSON parsing', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 204,
      text: async () => '',
    });

    const result = await apiRequest('/api/v1/health');
    expect(result).toBeNull();
  });

  it('throws normalized ApiError with connection message on network errors', async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));

    await expect(apiRequest('/api/v1/research')).rejects.toThrow(ApiError);
    await expect(apiRequest('/api/v1/research')).rejects.toThrow('Unable to connect to the server.');
  });

  it('throws normalized ApiError on request timeout (AbortError)', async () => {
    const abortError = new Error('The user aborted a request.');
    abortError.name = 'AbortError';

    global.fetch = vi.fn().mockRejectedValue(abortError);

    await expect(apiRequest('/api/v1/research')).rejects.toThrow(ApiError);
    await expect(apiRequest('/api/v1/research')).rejects.toThrow('Request timed out. Please try again.');
  });

  it('throws normalized ApiError when server returns invalid JSON', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => '<html><body>502 Bad Gateway</body></html>',
    });

    await expect(apiRequest('/api/v1/research')).rejects.toThrow(ApiError);
    await expect(apiRequest('/api/v1/research')).rejects.toThrow('Server returned an invalid JSON response.');
  });

  it('throws normalized ApiError with HTTP status code when response is not ok', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 403,
      text: async () => JSON.stringify({ message: 'Access forbidden by security policy' }),
    });

    try {
      await apiRequest('/api/v1/research');
      expect.unreachable('Should have thrown an error');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect(err.message).toBe('Request failed with status 403.');
      expect(err.status).toBe(403);
    }
  });

  it('correctly handles 500 internal server errors with status preservation', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 500,
      text: async () => JSON.stringify({ error: 'Internal server error' }),
    });

    try {
      await apiRequest('/api/v1/research');
      expect.unreachable('Should have thrown an error');
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect(err.message).toBe('Request failed with status 500.');
      expect(err.status).toBe(500);
    }
  });

  it('polls until a terminal job state and reports the observed states', async () => {
    vi.useFakeTimers();
    const jobs = [
      { job_id: 'job-1', status: 'queued' },
      { job_id: 'job-1', status: 'succeeded', result: { store_id: 1 } },
    ];
    global.fetch = vi.fn().mockImplementation(async () => ({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(jobs.shift()),
    }));
    const observed = [];

    const pending = pollResearchJob('job-1', (status) => observed.push(status), {
      intervalMs: 10,
      timeoutMs: 100,
    });
    await vi.advanceTimersByTimeAsync(10);
    const result = await pending;

    expect(result.status).toBe('succeeded');
    expect(observed).toEqual(['queued', 'succeeded']);
    expect(global.fetch).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it('rejects a job response with a mismatched job ID', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      text: async () => JSON.stringify({ job_id: 'other-job', status: 'queued' }),
    });

    await expect(pollResearchJob('job-1')).rejects.toThrow(
      'Server returned an invalid research job status.'
    );
  });
});
