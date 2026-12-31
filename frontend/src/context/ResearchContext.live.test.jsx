import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { ResearchProvider } from './ResearchContext.jsx';
import useResearch from '../hooks/useResearch.js';

vi.mock('../config/index.js', () => ({ isApiConfigured: true }));
vi.mock('../services/api.js', () => ({
  apiRequest: vi.fn(),
  pollResearchJob: vi.fn(),
}));

import { apiRequest, pollResearchJob } from '../services/api.js';

function TestConsumer() {
  const { handleSearch, handleDownloadJson, result, error, researchStatus } = useResearch();
  return (
    <div>
      <button onClick={(event) => handleSearch(event, 'example.com')}>Search</button>
      <button onClick={handleDownloadJson}>Download JSON</button>
      <span data-testid="status">{researchStatus}</span>
      {error && <span data-testid="error">{error}</span>}
      {result && <span data-testid="result">{result.store?.name}</span>}
    </div>
  );
}

describe('ResearchContext live API flow', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('submits the backend contract and polls before rendering the result', async () => {
    apiRequest.mockResolvedValueOnce({ job_id: 'job-1', status: 'queued' });
    pollResearchJob.mockImplementation(async (jobId, onStatus) => {
      expect(jobId).toBe('job-1');
      onStatus('processing');
      onStatus('succeeded');
      return {
        status: 'succeeded',
        result: {
          input_url: 'https://example.com',
          name: 'Example Store',
          platform: 'unknown',
          evidence: [],
        },
      };
    });
    render(
      <ResearchProvider>
        <TestConsumer />
      </ResearchProvider>
    );

    await act(async () => {
      screen.getByRole('button', { name: 'Search' }).click();
    });

    expect(apiRequest).toHaveBeenCalledWith('/api/v1/research', {
      method: 'POST',
      body: JSON.stringify({ store_url: 'https://example.com' }),
    });
    expect(pollResearchJob).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('result')).toHaveTextContent('Example Store');
    expect(screen.getByTestId('status')).toHaveTextContent('succeeded');

    const savedProfile = {
      domain: 'example.com',
      input_url: 'https://example.com',
      name: 'Example Store',
    };
    apiRequest.mockResolvedValue(savedProfile);
    const clickDownload = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {});

    await act(async () => {
      screen.getByRole('button', { name: 'Download JSON' }).click();
    });

    expect(apiRequest).toHaveBeenLastCalledWith(
      '/api/v1/jobs/job-1/export.json'
    );
    expect(clickDownload).toHaveBeenCalledOnce();
  });

  it('does not replace a live API failure with mock success data', async () => {
    apiRequest.mockRejectedValue(new Error('Backend is unavailable.'));
    render(
      <ResearchProvider>
        <TestConsumer />
      </ResearchProvider>
    );

    await act(async () => {
      screen.getByRole('button', { name: 'Search' }).click();
    });

    expect(screen.queryByTestId('result')).not.toBeInTheDocument();
    expect(screen.getByTestId('error')).toHaveTextContent('Backend is unavailable.');
    expect(screen.getByTestId('status')).toHaveTextContent('failed');
  });
});
