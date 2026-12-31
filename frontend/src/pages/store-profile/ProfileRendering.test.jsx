import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import StoreProfilePage from './StoreProfilePage.jsx';
import ProductsPage from '../products/ProductsPage.jsx';
import EvidenceContactsPage from '../evidence-contacts/EvidenceContactsPage.jsx';
import { ResearchContext } from '../../context/researchContextInstance.js';
import {
  mockStoreProfile,
  mockBlockedStoreProfile,
  mockUncertainStoreProfile,
} from '../../services/mockApi.js';

/**
 * Helper to render components wrapped in ResearchContext and MemoryRouter.
 */
function renderWithProviders(ui, { result = null } = {}) {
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
      <MemoryRouter>{ui}</MemoryRouter>
    </ResearchContext.Provider>
  );
}

describe('Profile Rendering (StoreProfilePage.jsx)', () => {
  describe('Normal mock response (mockStoreProfile)', () => {
    it('renders store name, website URL, records analyzed, and about text', () => {
      renderWithProviders(<StoreProfilePage profile={mockStoreProfile} />);

      // Verified field contents
      expect(screen.getByText('Sample Fashion Store')).toBeInTheDocument();
      expect(screen.getByText('https://example.com')).toBeInTheDocument();
      expect(screen.getByText('18')).toBeInTheDocument();
      expect(
        screen.getByText(/A contemporary apparel and accessories storefront offering sustainable casual wear/i)
      ).toBeInTheDocument();

      // Mock Notice and Badge
      expect(screen.getByText(/Frontend Mock Data:/i)).toBeInTheDocument();
      expect(screen.getByText('Mock Preview')).toBeInTheDocument();

      // Access blocked banner must NOT be present
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('consumes result directly from ResearchContext when no prop is supplied', () => {
      renderWithProviders(<StoreProfilePage />, { result: mockStoreProfile });

      expect(screen.getByText('Sample Fashion Store')).toBeInTheDocument();
      expect(screen.getByText('https://example.com')).toBeInTheDocument();
      expect(screen.getByText('18')).toBeInTheDocument();
    });
  });

  describe('Blocked mock response (mockBlockedStoreProfile)', () => {
    it('renders Access Blocked alert and does not display unobserved about text', () => {
      renderWithProviders(<StoreProfilePage profile={mockBlockedStoreProfile} />);

      // Store identity
      expect(screen.getByText('Protected Luxury Store')).toBeInTheDocument();
      expect(screen.getByText('https://luxury-protected.example.com')).toBeInTheDocument();

      // Blocked alert banner
      const alert = screen.getByRole('alert');
      expect(alert).toBeInTheDocument();
      expect(alert).toHaveTextContent(/Access Blocked: The target website could not be accessed due to bot detection/i);

      // Unobserved about field displays fallback
      expect(screen.getByText('Not observed')).toBeInTheDocument();
      expect(screen.getByText('0')).toBeInTheDocument();
    });
  });

  describe('Uncertain mock response (mockUncertainStoreProfile)', () => {
    it('renders uncertain store data and partial records accurately', () => {
      renderWithProviders(<StoreProfilePage profile={mockUncertainStoreProfile} />);

      expect(screen.getByText('Custom Niche Brand')).toBeInTheDocument();
      expect(screen.getByText('https://niche-store.example.com')).toBeInTheDocument();
      expect(screen.getByText('4')).toBeInTheDocument();
      expect(screen.getByText('Not observed')).toBeInTheDocument();
    });
  });

  describe('Missing or unavailable fields', () => {
    it('renders EmptyState guidance when profile is null or uninitialized', () => {
      renderWithProviders(<StoreProfilePage profile={null} />, { result: null });

      expect(screen.getByText('No store profile available yet')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /go to dashboard/i })).toBeInTheDocument();
    });

    it('renders dashes and "Not observed" fallbacks when fields are null or undefined', () => {
      const emptyProfile = {
        isMock: false,
        status: 'succeeded',
        base_url: null,
        records_analyzed: null,
        store: {
          name: null,
          about: null,
        },
      };

      renderWithProviders(<StoreProfilePage profile={emptyProfile} />);

      // Verified badge when isMock is false
      expect(screen.getByText('Verified Profile')).toBeInTheDocument();

      // Fallbacks
      expect(screen.getByText('Not observed')).toBeInTheDocument();
      const dashes = screen.getAllByText('—');
      expect(dashes.length).toBeGreaterThanOrEqual(2);
    });
  });
});

describe('Associated Section Rendering (Products & Evidence Views)', () => {
  it('renders extracted products table when products are present in mock response', () => {
    renderWithProviders(<ProductsPage products={mockStoreProfile.products} />);

    expect(screen.getByText('Classic Cotton Crewneck T-Shirt')).toBeInTheDocument();
    expect(screen.getByText('Slim Fit Indigo Denim Jeans')).toBeInTheDocument();
    expect(screen.getByText('Leather Everyday Crossbody Bag')).toBeInTheDocument();
    expect(screen.getByText('3 Items')).toBeInTheDocument();
    expect(screen.getAllByText('899').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('2499').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('3200').length).toBeGreaterThanOrEqual(1);
  });

  it('renders "0 Observed" and empty state when products list is empty (e.g. blocked store)', () => {
    renderWithProviders(<ProductsPage products={mockBlockedStoreProfile.products} />);

    expect(screen.getByText('0 Observed')).toBeInTheDocument();
    expect(screen.getByText('No products extracted from public pages')).toBeInTheDocument();
  });

  it('renders observed public contacts and evidence audit records from mock response', () => {
    renderWithProviders(
      <EvidenceContactsPage
        contactSocial={mockStoreProfile.contact_social}
        evidenceRecords={mockStoreProfile.evidence_records}
      />
    );

    expect(screen.getAllByText('support@example.com').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('+1-800-555-0199').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Instagram')).toBeInTheDocument();
    expect(screen.getByText('Twitter / X')).toBeInTheDocument();

    // Evidence table items
    expect(screen.getByText('platform')).toBeInTheDocument();
    expect(screen.getByText('product.price')).toBeInTheDocument();
    expect(screen.getAllByText('DOM').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('JSON_LD')).toBeInTheDocument();
  });

  it('displays "Not observed" contacts when channels are null in blocked fixture', () => {
    renderWithProviders(
      <EvidenceContactsPage
        contactSocial={mockBlockedStoreProfile.contact_social}
        evidenceRecords={mockBlockedStoreProfile.evidence_records}
      />
    );

    const notObservedBadges = screen.getAllByText('Not observed');
    expect(notObservedBadges.length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('crawl.status')).toBeInTheDocument();
    expect(screen.getByText('HTTP 403 Forbidden - Access Blocked')).toBeInTheDocument();
  });
});
