import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { buildReportModel } from './reportMapper.js';
import { buildXlsxWorkbookData, generateXlsxBlob } from './xlsxReportTemplate.js';
import { buildPdfHtmlTemplate } from './pdfReportTemplate.js';
import ExportsReportsPage from '../pages/exports-reports/ExportsReportsPage.jsx';
import { ResearchContext } from '../context/researchContextInstance.js';
import {
  mockStoreProfile,
  mockWooCommerceProfile,
  mockMagentoProfile,
  mockBlockedStoreProfile,
} from '../services/mockApi.js';

describe('Day 13 Single-Store XLSX & PDF Report Templates', () => {
  it('maps all 11 required sections and preserves null prices as "—" (never 0)', () => {
    const model = buildReportModel(mockMagentoProfile, '2026-12-01T10:00:00Z');

    expect(model.generatedAt).toBe('2026-12-01 10:00:00 UTC');
    expect(model.storeName).toBe('Apex Industrial Supply');
    expect(model.products[0].price).toBe('—');
    expect(model.fitScore.score).toBe('Insufficient Data');
    expect(model.limitations.length).toBeGreaterThanOrEqual(2);
  });

  it('builds 5 canonical XLSX worksheets including Overview, Products, Tech, Score/Narrative, Evidence', () => {
    const { sheets } = buildXlsxWorkbookData(mockStoreProfile, '2026-12-01T10:00:00Z');

    expect(sheets.map((s) => s.name)).toEqual([
      'Overview & Scope',
      'Products',
      'Tech & Marketing',
      'Score & Narrative',
      'Evidence & Limitations',
    ]);

    const productsSheet = sheets[1];
    expect(productsSheet.rows[1][0]).toBe('Classic Cotton Crewneck T-Shirt');
  });

  it('generates a valid PK ZIP binary Blob for OOXML .xlsx download', async () => {
    const blob = generateXlsxBlob(mockWooCommerceProfile, '2026-12-01T10:00:00Z');

    expect(blob).toBeInstanceOf(Blob);
    expect(blob.type).toBe('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
    expect(blob.size).toBeGreaterThan(500);

    const bytes = new Uint8Array(await blob.arrayBuffer());
    // PK\x03\x04 local file header magic bytes
    expect(bytes[0]).toBe(0x50);
    expect(bytes[1]).toBe(0x4b);
    expect(bytes[2]).toBe(0x03);
    expect(bytes[3]).toBe(0x04);
  });

  it('builds escaped printable HTML PDF brief preserving blocked statuses without XSS', () => {
    const xssFixture = {
      ...mockBlockedStoreProfile,
      store: { name: '<script>alert(1)</script>Store', about: null },
    };

    const html = buildPdfHtmlTemplate(xssFixture, '2026-12-01T10:00:00Z');
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;Store');
    expect(html).toContain('Blocked');
  });

  it('honestly labels XLSX and PDF as Prototype · D1 Pending in ExportsReportsPage and opens PDF preview', async () => {
    const user = userEvent.setup();
    const contextValue = {
      result: mockStoreProfile,
      handleDownloadJson: vi.fn(),
    };

    render(
      <ResearchContext.Provider value={contextValue}>
        <MemoryRouter>
          <ExportsReportsPage />
        </MemoryRouter>
      </ResearchContext.Provider>
    );

    expect(screen.getAllByText('Prototype · D1 Pending')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: /preview pdf template/i }));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByText('Single-Store PDF Brief Template (Prototype)')).toBeInTheDocument();
    expect(screen.getByText('Sample Fashion Store')).toBeInTheDocument();
  });
});
