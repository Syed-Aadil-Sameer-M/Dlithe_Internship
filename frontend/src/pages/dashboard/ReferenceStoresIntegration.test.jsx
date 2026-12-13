import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import DashboardPage from './DashboardPage.jsx';
import StoreProfilePage from '../store-profile/StoreProfilePage.jsx';
import ProductsPage from '../products/ProductsPage.jsx';
import PlatformTechPage from '../platform-tech/PlatformTechPage.jsx';
import EvidenceContactsPage from '../evidence-contacts/EvidenceContactsPage.jsx';
import ExportsReportsPage from '../exports-reports/ExportsReportsPage.jsx';
import { ResearchContext } from '../../context/researchContextInstance.js';
import {
  mockStoreProfile,
  mockWooCommerceProfile,
  mockMagentoProfile,
  mockBlockedStoreProfile,
} from '../../services/mockApi.js';

function renderWithResult(ui, result, extraContext = {}) {
  const contextValue = {
    result,
    loading: false,
    error: '',
    researchStatus: result?.status || 'idle',
    storeInput: result?.base_url || '',
    jobId: 'ref-job-1',
    jobInfo: { job_id: 'ref-job-1', status: result?.status || 'idle', progress: null },
    isApiConfigured: false,
    setStoreInput: vi.fn(),
    setError: vi.fn(),
    setLoading: vi.fn(),
    setResearchStatus: vi.fn(),
    setResult: vi.fn(),
    handleSearch: vi.fn(),
    handleReset: vi.fn(),
    retryLastSearch: vi.fn(),
    loadReferenceFixture: vi.fn(),
    handleDownloadJson: vi.fn(),
    theme: 'light',
    toggleTheme: vi.fn(),
    ...extraContext,
  };

  return render(
    <ResearchContext.Provider value={contextValue}>
      <MemoryRouter>{ui}</MemoryRouter>
    </ResearchContext.Provider>
  );
}

describe('Day 14 Complete Integration Across 3 Reference Store Archetypes', () => {
  it.each([
    ['Shopify', mockStoreProfile, 'Sample Fashion Store', '82'],
    ['WooCommerce', mockWooCommerceProfile, 'Artisan Home & Roast Co.', '64'],
    ['Magento', mockMagentoProfile, 'Apex Industrial Supply', 'Insufficient Data for Published Score'],
    ['Blocked HTTP 403', mockBlockedStoreProfile, 'Protected Luxury Store', 'Insufficient Data for Published Score'],
  ])(
    'renders integrated Dashboard + all 5 sub-pages cleanly for %s fixture',
    (_label, fixture, expectedStoreName, expectedScoreMarker) => {
      const { unmount } = renderWithResult(<DashboardPage />, fixture);
      expect(screen.getAllByText(expectedStoreName).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText(expectedScoreMarker).length).toBeGreaterThanOrEqual(1);
      unmount();

      const profileView = renderWithResult(<StoreProfilePage />, fixture);
      expect(screen.getByText(expectedStoreName)).toBeInTheDocument();
      expect(screen.getByText('Scan Scope & Scanned Pages')).toBeInTheDocument();
      profileView.unmount();

      const productsView = renderWithResult(<ProductsPage />, fixture);
      expect(screen.getByText('Sample Products & Pricing')).toBeInTheDocument();
      productsView.unmount();

      const techView = renderWithResult(<PlatformTechPage />, fixture);
      expect(screen.getByText('E-Commerce Platform')).toBeInTheDocument();
      expect(screen.getByText('SMS Marketing Observations')).toBeInTheDocument();
      techView.unmount();

      const evidenceView = renderWithResult(<EvidenceContactsPage />, fixture);
      expect(screen.getByText('Evidence & Public Contacts')).toBeInTheDocument();
      evidenceView.unmount();

      const reportsView = renderWithResult(<ExportsReportsPage />, fixture);
      expect(screen.getByText('Research Reports & Exports')).toBeInTheDocument();
      reportsView.unmount();
    }
  );
});
