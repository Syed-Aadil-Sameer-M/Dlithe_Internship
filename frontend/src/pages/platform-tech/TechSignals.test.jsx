import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import PlatformTechPage from './PlatformTechPage.jsx';
import { ResearchContext } from '../../context/researchContextInstance.js';
import {
  mockStoreProfile,
  mockWooCommerceProfile,
  mockMagentoProfile,
  mockBlockedStoreProfile,
} from '../../services/mockApi.js';

function renderTechPage(result) {
  const contextValue = {
    result,
    loading: false,
    error: '',
    researchStatus: result?.status || 'idle',
    storeInput: '',
    setStoreInput: vi.fn(),
    setError: vi.fn(),
    setLoading: vi.fn(),
    setResearchStatus: vi.fn(),
    setResult: vi.fn(),
    handleSearch: vi.fn(),
    handleReset: vi.fn(),
    handleDownloadJson: vi.fn(),
    theme: 'light',
    toggleTheme: vi.fn(),
  };

  return render(
    <ResearchContext.Provider value={contextValue}>
      <MemoryRouter>
        <PlatformTechPage />
      </MemoryRouter>
    </ResearchContext.Provider>
  );
}

describe('Day 10 Technology & Marketing Signals (PlatformTechPage.jsx)', () => {
  it('renders all 6 required signal categories for Shopify reference store', () => {
    renderTechPage(mockStoreProfile);

    expect(screen.getByText('E-Commerce Platform')).toBeInTheDocument();
    expect(screen.getAllByText('Shopify').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Marketing Tools')).toBeInTheDocument();
    expect(screen.getByText('Klaviyo')).toBeInTheDocument();
    expect(screen.getByText('Review Applications')).toBeInTheDocument();
    expect(screen.getByText('Yotpo')).toBeInTheDocument();
    expect(screen.getByText('Signup Forms & Modals')).toBeInTheDocument();
    expect(screen.getByText('Discount & Offer Signals')).toBeInTheDocument();
    expect(screen.getByText('SMS Marketing Observations')).toBeInTheDocument();
  });

  it('never styles or words a possible detection (Unverified) as a confirmed installation', () => {
    renderTechPage(mockWooCommerceProfile);

    expect(screen.getByText('Judge.me')).toBeInTheDocument();
    expect(screen.getByText('Possible Detection')).toBeInTheDocument();
    expect(screen.getByText(/residual Judge\.me CSS class matched without active widget payload/i)).toBeInTheDocument();
  });

  it('qualifies Klaviyo inline snippet on Magento store as Unverified / Possible Detection', () => {
    renderTechPage(mockMagentoProfile);

    expect(screen.getAllByText('Magento').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Klaviyo')).toBeInTheDocument();
    expect(screen.getByText('Possible Detection')).toBeInTheDocument();
    expect(screen.getByText(/not a confirmed installation/i)).toBeInTheDocument();
  });

  it('displays explicit public-page scope disclaimer and blocked propagation cleanly', () => {
    renderTechPage(mockBlockedStoreProfile);

    expect(screen.getAllByText('Blocked').length).toBeGreaterThanOrEqual(4);
    expect(screen.getByText(/Based on scanned public pages/i)).toBeInTheDocument();
  });
});
