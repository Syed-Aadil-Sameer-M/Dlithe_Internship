import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ProductsPage from './ProductsPage.jsx';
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

describe('D3 Product Extraction Contract Alignment (ProductsPage.jsx)', () => {
  describe('Multiple products and required fields mapping', () => {
    const multiProducts = [
      {
        title: 'Running Shoes Pro',
        url: 'https://example.com/shoes',
        price: 4999,
        currency: 'INR',
        description: 'High performance running sneakers.',
        availability: 'InStock',
        original_price: 5999,
        discount_price: 4999,
      },
      {
        title: 'Lightweight Windbreaker',
        url: 'https://example.com/jacket',
        price: 2499,
        currency: 'INR',
        description: 'Weather-resistant lightweight running jacket.',
        availability: 'OutOfStock',
        original_price: 2499,
        discount_price: null,
      },
      {
        title: 'Performance Socks (3-Pack)',
        url: 'https://example.com/socks',
        price: 599,
        currency: 'INR',
        description: 'Cushioned athletic socks.',
        availability: 'Available',
        original_price: null,
        discount_price: null,
      },
    ];

    it('renders all multiple products with their badge count', () => {
      renderWithProviders(<ProductsPage products={multiProducts} />);

      expect(screen.getByText('3 Items')).toBeInTheDocument();
      expect(screen.getByText('Running Shoes Pro')).toBeInTheDocument();
      expect(screen.getByText('Lightweight Windbreaker')).toBeInTheDocument();
      expect(screen.getByText('Performance Socks (3-Pack)')).toBeInTheDocument();
    });

    it('preserves distinct table columns for price, original_price, and discount_price', () => {
      renderWithProviders(<ProductsPage products={multiProducts} />);

      // Column headers
      expect(screen.getByRole('columnheader', { name: 'Price' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Orig. Price' })).toBeInTheDocument();
      expect(screen.getByRole('columnheader', { name: 'Disc. Price' })).toBeInTheDocument();

      // Check values for Running Shoes Pro row
      const shoesRow = screen.getByText('Running Shoes Pro').closest('tr');
      const cells = within(shoesRow).getAllByRole('cell');
      // title, description, price, orig. price, disc. price, currency, availability, link
      expect(cells[0]).toHaveTextContent('Running Shoes Pro');
      expect(cells[1]).toHaveTextContent('High performance running sneakers.');
      expect(cells[2]).toHaveTextContent('4999');
      expect(cells[3]).toHaveTextContent('5999');
      expect(cells[4]).toHaveTextContent('4999');
      expect(cells[5]).toHaveTextContent('INR');
    });
  });

  describe('Products with missing optional fields', () => {
    it('handles products where all optional fields are omitted or null without crashing', () => {
      const minimalProduct = [
        {
          title: null,
          url: null,
          price: null,
          currency: null,
          description: null,
          availability: null,
          original_price: null,
          discount_price: null,
        },
      ];

      renderWithProviders(<ProductsPage products={minimalProduct} />);

      expect(screen.getByText('1 Items')).toBeInTheDocument();

      const row = screen.getByRole('row', { name: /not observed/i });
      const dashes = within(row).getAllByText('—');
      // title(—), desc(—), price(—), orig(—), disc(—), currency(—), link(—)
      expect(dashes.length).toBeGreaterThanOrEqual(6);

      // Availability defaults to canonical "Not observed" badge
      expect(within(row).getByText('Not observed')).toBeInTheDocument();
    });

    it('never replaces missing price with 0', () => {
      const productWithNullPrice = [
        {
          title: 'Catalog Item Without Price',
          price: null,
          currency: 'USD',
        },
      ];

      renderWithProviders(<ProductsPage products={productWithNullPrice} />);

      const row = screen.getByText('Catalog Item Without Price').closest('tr');
      // Must not display "0" as a price
      expect(within(row).queryByText('0')).not.toBeInTheDocument();
      // Price cell should display fallback "—"
      const cells = within(row).getAllByRole('cell');
      expect(cells[2]).toHaveTextContent('—');
    });

    it('correctly displays factual price of 0 (e.g. promotional/free item)', () => {
      const freeProduct = [
        {
          title: 'Complimentary Sticker Pack',
          price: 0,
          currency: 'USD',
        },
      ];

      renderWithProviders(<ProductsPage products={freeProduct} />);

      const row = screen.getByText('Complimentary Sticker Pack').closest('tr');
      expect(within(row).getByText('0')).toBeInTheDocument();
    });

    it('does not calculate original_price or discount_price when not provided by source', () => {
      const productWithoutOrigDisc = [
        {
          title: 'Fixed Price Item',
          price: 1500,
          original_price: null,
          discount_price: null,
        },
      ];

      renderWithProviders(<ProductsPage products={productWithoutOrigDisc} />);

      const row = screen.getByText('Fixed Price Item').closest('tr');
      const cells = within(row).getAllByRole('cell');
      // Price is 1500
      expect(cells[2]).toHaveTextContent('1500');
      // Orig. Price is "—" (not calculated or assumed)
      expect(cells[3]).toHaveTextContent('—');
      // Disc. Price is "—" (not calculated or assumed)
      expect(cells[4]).toHaveTextContent('—');
    });

    it('renders safe external links with rel="noopener noreferrer" and target="_blank"', () => {
      const productWithLink = [
        {
          title: 'Direct Link Item',
          url: 'https://example.com/direct-link',
          price: 799,
        },
      ];

      renderWithProviders(<ProductsPage products={productWithLink} />);

      const link = screen.getByRole('link', { name: /view/i });
      expect(link).toHaveAttribute('href', 'https://example.com/direct-link');
      expect(link).toHaveAttribute('target', '_blank');
      expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    });
  });

  describe('Empty products list and null context handling', () => {
    it('displays 0 Observed badge and empty state when products array is empty', () => {
      renderWithProviders(<ProductsPage products={[]} />);

      expect(screen.getByText('0 Observed')).toBeInTheDocument();
      expect(screen.getByText('No products extracted from public pages')).toBeInTheDocument();
    });

    it('displays guidance empty state when result context is null and no prop is supplied', () => {
      renderWithProviders(<ProductsPage />, { result: null });

      expect(screen.getByText('No products extracted yet')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: /go to dashboard/i })).toBeInTheDocument();
    });
  });
});
