import { describe, it, expect, vi } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import { ResearchProvider } from './ResearchContext.jsx';
import useResearch from '../hooks/useResearch.js';

function TestConsumer() {
  const {
    storeInput,
    setStoreInput,
    result,
    error,
    loading,
    researchStatus,
    handleSearch,
  } = useResearch();

  return (
    <div>
      <input
        aria-label="store input"
        value={storeInput}
        onChange={(e) => setStoreInput(e.target.value)}
      />
      <button onClick={(e) => handleSearch(e)}>Search Current Input</button>
      <button onClick={(e) => handleSearch(e, 'Nike')}>Search Nike</button>
      <button onClick={(e) => handleSearch(e, 'example.com')}>Search example.com</button>
      <button onClick={(e) => handleSearch(e, 'h')}>Search Incomplete h</button>

      <span data-testid="status">{researchStatus}</span>
      <span data-testid="loading">{loading ? 'loading' : 'idle'}</span>
      {error && <span data-testid="error">{error}</span>}
      {result && (
        <div data-testid="result">
          <span data-testid="query-type">{result.queryType}</span>
          <span data-testid="store-name">{result.store?.name}</span>
          <span data-testid="base-url">{result.base_url ?? 'null'}</span>
          <span data-testid="is-mock">{result.isMock ? 'mock' : 'real'}</span>
          <span data-testid="result-status">{result.status}</span>
        </div>
      )}
    </div>
  );
}

describe('ResearchContext (Store Name vs URL Execution)', () => {
  it('handles plain store name search without inventing a website URL', async () => {
    vi.useFakeTimers();
    render(
      <ResearchProvider>
        <TestConsumer />
      </ResearchProvider>
    );

    const searchBtn = screen.getByRole('button', { name: /search nike/i });

    await act(async () => {
      searchBtn.click();
    });

    // Advance through the simulated research steps
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });

    expect(screen.getByTestId('query-type')).toHaveTextContent('store_name');
    expect(screen.getByTestId('store-name')).toHaveTextContent('Nike');
    expect(screen.getByTestId('base-url')).toHaveTextContent('null');
    expect(screen.getByTestId('is-mock')).toHaveTextContent('mock');
    expect(screen.getByTestId('result-status')).toHaveTextContent('unsupported');

    vi.useRealTimers();
  });

  it('handles domain search, normalizes to HTTPS, and preserves URL extraction flow', async () => {
    vi.useFakeTimers();
    render(
      <ResearchProvider>
        <TestConsumer />
      </ResearchProvider>
    );

    const searchBtn = screen.getByRole('button', { name: /search example\.com/i });

    await act(async () => {
      searchBtn.click();
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });

    expect(screen.getByTestId('query-type')).toHaveTextContent('url');
    expect(screen.getByTestId('base-url')).toHaveTextContent('https://example.com');
    expect(screen.queryByTestId('error')).not.toBeInTheDocument();

    vi.useRealTimers();
  });

  it('rejects incomplete single character "h" and sets error state', async () => {
    render(
      <ResearchProvider>
        <TestConsumer />
      </ResearchProvider>
    );

    const searchBtn = screen.getByRole('button', { name: /search incomplete h/i });

    await act(async () => {
      searchBtn.click();
    });

    expect(screen.getByTestId('error')).toHaveTextContent('Please enter a valid store name or website URL.');
    expect(screen.queryByTestId('result')).not.toBeInTheDocument();
  });
});
