import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import { ResearchProvider } from './ResearchContext.jsx';
import useResearch from '../hooks/useResearch.js';

vi.mock('../config/index.js', () => ({
  API_BASE_URL: 'https://api.example.com',
  isApiConfigured: true,
}));

function PollingHarness() {
  const {
    jobId,
    jobInfo,
    researchStatus,
    result,
    error,
    loading,
    handleSearch,
    handleReset,
  } = useResearch();

  return (
    <div>
      <button onClick={(e) => handleSearch(e, 'https://shop.example.com')}>
        Start Live Research
      </button>
      <button onClick={handleReset}>Reset</button>
      <span data-testid="job-id">{jobId || 'none'}</span>
      <span data-testid="status">{researchStatus}</span>
      <span data-testid="progress">{jobInfo?.progress ?? 'none'}</span>
      <span data-testid="loading">{loading ? 'yes' : 'no'}</span>
      <span data-testid="error">{error || 'none'}</span>
      <span data-testid="store-name">{result?.store?.name || 'none'}</span>
      <span data-testid="is-mock">{result?.isMock ? 'yes' : 'no'}</span>
    </div>
  );
}

describe('Day 8 Live API Submission & Bounded Job Polling', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    global.fetch = originalFetch;
  });

  it('submits target to POST /api/v1/research, retains job_id, polls GET /api/v1/jobs/{job_id}, and stops on succeeded', async () => {
    const completedPayload = {
      status: 'succeeded',
      base_url: 'https://shop.example.com',
      store: { name: 'Live Verified Store', about: 'Live API description' },
      products: [],
      evidence_records: [],
    };

    const fetchMock = vi
      .fn()
      // 1. Initial POST /api/v1/research -> returns queued job_id
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        text: async () => JSON.stringify({ job_id: 'job_abc_123', status: 'queued', progress: 10 }),
      })
      // 2. First poll -> crawling
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ job_id: 'job_abc_123', status: 'crawling', progress: 45 }),
      })
      // 3. Second poll -> processing
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ job_id: 'job_abc_123', status: 'processing', progress: 80 }),
      })
      // 4. Third poll -> terminal succeeded with result
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () =>
          JSON.stringify({
            job_id: 'job_abc_123',
            status: 'succeeded',
            progress: 100,
            result: completedPayload,
          }),
      });

    global.fetch = fetchMock;

    render(
      <ResearchProvider>
        <PollingHarness />
      </ResearchProvider>
    );

    await act(async () => {
      screen.getByRole('button', { name: /start live research/i }).click();
    });

    expect(screen.getByTestId('job-id')).toHaveTextContent('job_abc_123');
    expect(screen.getByTestId('status')).toHaveTextContent('queued');

    // Poll 1: crawling
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1550);
    });
    expect(screen.getByTestId('status')).toHaveTextContent('crawling');
    expect(screen.getByTestId('progress')).toHaveTextContent('45');

    // Poll 2: processing
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1550);
    });
    expect(screen.getByTestId('status')).toHaveTextContent('processing');

    // Poll 3: terminal succeeded
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1550);
    });
    expect(screen.getByTestId('status')).toHaveTextContent('succeeded');
    expect(screen.getByTestId('store-name')).toHaveTextContent('Live Verified Store');
    expect(screen.getByTestId('loading')).toHaveTextContent('no');
    expect(screen.getByTestId('is-mock')).toHaveTextContent('no');

    // Verify polling stopped (no further calls after terminal state)
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      'https://api.example.com/api/v1/research',
      expect.objectContaining({ method: 'POST' })
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      'https://api.example.com/api/v1/jobs/job_abc_123',
      expect.objectContaining({ method: 'GET' })
    );
  });

  it('stops polling immediately when job reaches terminal "blocked" state', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        text: async () => JSON.stringify({ job_id: 'job_blk_1', status: 'queued' }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        text: async () =>
          JSON.stringify({
            job_id: 'job_blk_1',
            status: 'blocked',
            error: { message: 'HTTP 403 anti-bot restriction encountered.' },
          }),
      });

    global.fetch = fetchMock;

    render(
      <ResearchProvider>
        <PollingHarness />
      </ResearchProvider>
    );

    await act(async () => {
      screen.getByRole('button', { name: /start live research/i }).click();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });

    expect(screen.getByTestId('status')).toHaveTextContent('blocked');
    expect(screen.getByTestId('error')).toHaveTextContent('HTTP 403 anti-bot restriction encountered.');
    expect(screen.getByTestId('loading')).toHaveTextContent('no');

    // Polling must not continue after terminal blocked state
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('does NOT fall back to hardcoded mock data when live API returns 503 unavailable', async () => {
    global.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 503,
      text: async () => JSON.stringify({ detail: 'Worker queue temporarily offline' }),
    });

    render(
      <ResearchProvider>
        <PollingHarness />
      </ResearchProvider>
    );

    await act(async () => {
      screen.getByRole('button', { name: /start live research/i }).click();
    });

    expect(screen.getByTestId('status')).toHaveTextContent('unavailable');
    expect(screen.getByTestId('store-name')).toHaveTextContent('none');
    expect(screen.getByTestId('error')).toHaveTextContent(/Worker queue temporarily offline/i);
    expect(screen.getByTestId('loading')).toHaveTextContent('no');
  });
});
