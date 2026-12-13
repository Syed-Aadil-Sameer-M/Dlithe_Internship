import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import EvidenceContactsPage from './EvidenceContactsPage.jsx';
import { ResearchContext } from '../../context/researchContextInstance.js';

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

describe('D3 EvidenceRecord Contract Alignment (EvidenceContactsPage.jsx)', () => {
  describe('Consumes evidence_records and displays all seven core fields', () => {
    const canonicalEvidenceRecords = [
      {
        field: 'platform.name',
        value: 'Shopify',
        status: 'Found',
        method: 'DOM_QUERY',
        confidence: 0.98,
        observed_at: '2026-11-28T14:30:00Z',
        source_url: 'https://example.com',
      },
      {
        field: 'product.price',
        value: '899',
        status: 'Found',
        method: 'JSON_LD',
        confidence: 1.0,
        observed_at: '2026-11-28T14:30:15Z',
        source_url: 'https://example.com/products/item-1',
      },
    ];

    it('renders field, value, status, method, confidence, observed_at, and source_url columns', () => {
      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={canonicalEvidenceRecords}
        />
      );

      // Verify table column headers
      expect(screen.getByRole('columnheader', { name: 'Field Key' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Observed Value' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Status' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Method' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Confidence' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Observed At' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Source URL' })).toBeInTheDocument();

      // Row 1 values
      expect(screen.getByText('platform.name')).toBeInTheDocument();
      expect(screen.getByText('Shopify')).toBeInTheDocument();
      expect(screen.getByText('DOM_QUERY')).toBeInTheDocument();
      expect(screen.getByText('98%')).toBeInTheDocument();
      expect(screen.getByText('2026-11-28 14:30:00 UTC')).toBeInTheDocument();

      // Row 2 values
      expect(screen.getByText('product.price')).toBeInTheDocument();
      expect(screen.getByText('JSON_LD')).toBeInTheDocument();
      expect(screen.getByText('100%')).toBeInTheDocument();
      expect(screen.getByText('2026-11-28 14:30:15 UTC')).toBeInTheDocument();
    });

    it('consumes evidence_records directly from ResearchContext without intermediate structure', () => {
      const mockResult = {
        contact_social: { email: null, phone: null, social_links: [] },
        evidence_records: [
          {
            field: 'contact.email',
            value: 'hello@store.com',
            status: 'Found',
            method: 'DOM',
            confidence: 0.95,
            observed_at: '2026-11-28T10:00:00Z',
            source_url: 'https://store.com/contact',
          },
        ],
      };

      renderWithProviders(<EvidenceContactsPage />, { result: mockResult });

      expect(screen.getByText('contact.email')).toBeInTheDocument();
      expect(screen.getByText('hello@store.com')).toBeInTheDocument();
      expect(screen.getByText('95%')).toBeInTheDocument();
    });
  });

  describe('Evidence with all six canonical statuses and distinct badge styling', () => {
    const sixCanonicalStatuses = [
      {
        field: 'status.found',
        value: 'active',
        status: 'Found',
      },
      {
        field: 'status.not_observed',
        value: null,
        status: 'Not observed',
      },
      {
        field: 'status.unavailable',
        value: null,
        status: 'Unavailable',
      },
      {
        field: 'status.unverified',
        value: 'guess',
        status: 'Unverified',
      },
      {
        field: 'status.blocked',
        value: '403 Forbidden',
        status: 'Blocked',
      },
      {
        field: 'status.error',
        value: '500 Server Error',
        status: 'Error',
      },
    ];

    it('renders all six canonical statuses with their distinct semantic classes', () => {
      const { container } = renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={sixCanonicalStatuses}
        />
      );

      // Verify all six distinct badge CSS classes are present
      expect(container.querySelector('.badge--found')).toBeInTheDocument();
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(container.querySelector('.badge--unavailable')).toBeInTheDocument();
      expect(container.querySelector('.badge--unverified')).toBeInTheDocument();
      expect(container.querySelector('.badge--blocked')).toBeInTheDocument();
      expect(container.querySelector('.badge--error')).toBeInTheDocument();

      // Verify each canonical label is visible in the audit trail
      expect(screen.getAllByText('Found').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Not observed').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Unverified').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Blocked').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Error').length).toBeGreaterThanOrEqual(1);
    });
  });

  describe('NOT_FOUND alias handling', () => {
    it('aliases NOT_FOUND and not_found to "Not observed" with badge--not-observed class', () => {
      const aliasRecords = [
        {
          field: 'store.policy',
          value: null,
          status: 'NOT_FOUND',
        },
        {
          field: 'store.social',
          value: null,
          status: 'not_found',
        },
      ];

      const { container } = renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={aliasRecords}
        />
      );

      const notObservedBadges = container.querySelectorAll('.badge--not-observed');
      expect(notObservedBadges.length).toBeGreaterThanOrEqual(2);
      expect(screen.queryByText('NOT_FOUND')).not.toBeInTheDocument();
      expect(screen.queryByText('not_found')).not.toBeInTheDocument();
      expect(screen.getAllByText('Not observed').length).toBeGreaterThanOrEqual(2);
    });
  });

  describe('Missing evidence values handling', () => {
    it('renders "—" for missing values without assuming factual strings or arbitrary values', () => {
      const missingValueRecords = [
        {
          field: 'tax.id',
          value: null,
          status: 'Not observed',
        },
        {
          field: 'vat.number',
          value: undefined,
          status: 'Unavailable',
        },
        {
          field: 'empty.value',
          value: '',
          status: 'Not observed',
        },
      ];

      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={missingValueRecords}
        />
      );

      const taxRow = screen.getByText('tax.id').closest('tr');
      expect(within(taxRow).getAllByText('—').length).toBeGreaterThanOrEqual(1);

      const vatRow = screen.getByText('vat.number').closest('tr');
      expect(within(vatRow).getAllByText('—').length).toBeGreaterThanOrEqual(1);
    });

    it('preserves valid factual values such as 0 and false', () => {
      const factualRecords = [
        {
          field: 'count.stores',
          value: 0,
          status: 'Found',
        },
        {
          field: 'is.franchise',
          value: false,
          status: 'Found',
        },
      ];

      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={factualRecords}
        />
      );

      expect(screen.getByText('count.stores')).toBeInTheDocument();
      expect(screen.getByText('0')).toBeInTheDocument();

      expect(screen.getByText('is.franchise')).toBeInTheDocument();
      expect(screen.getByText('false')).toBeInTheDocument();
    });
  });

  describe('Evidence source URL, confidence, and timestamp rendering', () => {
    it('renders safe external links with rel="noopener noreferrer" and target="_blank"', () => {
      const urlRecord = [
        {
          field: 'terms',
          value: 'Accepted',
          status: 'Found',
          source_url: 'https://example.com/terms-and-conditions',
        },
      ];

      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={urlRecord}
        />
      );

      const link = screen.getByRole('link', { name: /https:\/\/example\.com\/terms-and-conditions/i });
      expect(link).toHaveAttribute('href', 'https://example.com/terms-and-conditions');
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    });

    it('renders confidence percentages without changing their meaning', () => {
      const confRecords = [
        {
          field: 'conf.high',
          value: 'val',
          status: 'Found',
          confidence: 0.85,
        },
        {
          field: 'conf.perfect',
          value: 'val',
          status: 'Found',
          confidence: 1.0,
        },
        {
          field: 'conf.zero',
          value: 'val',
          status: 'Unverified',
          confidence: 0.0,
        },
        {
          field: 'conf.null',
          value: 'val',
          status: 'Not observed',
          confidence: null,
        },
      ];

      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={confRecords}
        />
      );

      expect(screen.getByText('85%')).toBeInTheDocument();
      expect(screen.getByText('100%')).toBeInTheDocument();
      expect(screen.getByText('0%')).toBeInTheDocument();
      // Null confidence renders "—"
      const nullRow = screen.getByText('conf.null').closest('tr');
      expect(within(nullRow).getAllByText('—').length).toBeGreaterThanOrEqual(1);
    });

    it('displays timestamps clearly in ISO UTC format and "—" when missing', () => {
      const timestampRecords = [
        {
          field: 'ts.valid',
          value: 'val',
          observed_at: '2026-11-25T08:45:00Z',
        },
        {
          field: 'ts.missing',
          value: 'val',
          observed_at: null,
        },
      ];

      renderWithProviders(
        <EvidenceContactsPage
          contactSocial={{}}
          evidenceRecords={timestampRecords}
        />
      );

      expect(screen.getByText('2026-11-25 08:45:00 UTC')).toBeInTheDocument();

      const missingRow = screen.getByText('ts.missing').closest('tr');
      expect(within(missingRow).getAllByText('—').length).toBeGreaterThanOrEqual(1);
    });
  });
});
