import { useEffect, useMemo } from 'react';
import StatusBadge from '../components/common/StatusBadge.jsx';
import { IconClose, IconDownload, IconExternalLink, IconFileText } from '../components/common/Icons.jsx';
import { buildReportModel } from './reportMapper.js';
import { buildPdfHtmlTemplate } from './pdfReportTemplate.js';
import './ReportPreviewModal.css';

/**
 * Single-store PDF Brief Template preview modal (Day 13 Prototype).
 * Renders all 11 Day 13 sections cleanly with Escape-to-close accessibility
 * and browser print-to-PDF / HTML download support.
 */
export default function ReportPreviewModal({ profile, onClose }) {
  const model = useMemo(() => buildReportModel(profile), [profile]);

  useEffect(() => {
    function onKeyDown(e) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  function handlePrintPdf() {
    if (typeof window.print === 'function') {
      window.print();
    }
  }

  function handleDownloadHtmlTemplate() {
    const html = buildPdfHtmlTemplate(profile);
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const storeIdentifier = model.storeName !== 'Not observed' ? model.storeName : 'store';
    const filename = `${storeIdentifier.toLowerCase().replace(/[^a-z0-9]/g, '_')}_pdf_brief_template.html`;
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div
      className="report-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="pdf-preview-title"
    >
      <div className="report-modal">
        <div className="report-modal__toolbar">
          <div className="report-modal__title-wrap">
            <IconFileText size={16} />
            <h2 id="pdf-preview-title" className="report-modal__title">
              Single-Store PDF Brief Template (Prototype)
            </h2>
          </div>
          <div className="report-modal__actions">
            <button
              type="button"
              className="button button--secondary button--sm"
              onClick={handleDownloadHtmlTemplate}
            >
              <IconDownload size={13} />
              <span>Save HTML Brief</span>
            </button>
            <button
              type="button"
              className="button button--primary button--sm"
              onClick={handlePrintPdf}
            >
              <IconFileText size={13} />
              <span>Print / Save as PDF</span>
            </button>
            <button
              type="button"
              className="icon-button"
              onClick={onClose}
              aria-label="Close report preview"
            >
              <IconClose size={15} />
            </button>
          </div>
        </div>

        <div className="report-modal__sheet">
          <header className="pdf-sheet__header">
            <div>
              <span className="pdf-sheet__eyebrow">E-Commerce Store Research Brief</span>
              <h3 className="pdf-sheet__store">{model.storeName}</h3>
              <p className="pdf-sheet__meta">
                <span>Generated: {model.generatedAt}</span>
                <span> · </span>
                <span>URL: {model.websiteUrl}</span>
              </p>
            </div>
            <StatusBadge status={model.overallStatus} />
          </header>

          <div className="pdf-sheet__notice">
            <strong>Scope &amp; Prototype Note:</strong> {model.scanScope.scopeNote}{' '}
            {model.isMock
              ? 'Data shown is from offline mock fixtures (not live server PDF export).'
              : 'Live server PDF generation route is pending D1 Week 3 integration.'}
          </div>

          <section className="pdf-sheet__section">
            <h4>1. Store Profile &amp; Scan Scope</h4>
            <p className="pdf-sheet__copy">{model.storeProfile.about}</p>
            <div className="pdf-sheet__kv-grid">
              <div><strong>Pages Scanned:</strong> {model.scanScope.pagesScannedCount} / {model.scanScope.maxPages}</div>
              <div><strong>Records Analyzed:</strong> {model.storeProfile.recordsAnalyzed}</div>
              <div><strong>Email:</strong> {model.contacts.email}</div>
              <div><strong>Phone:</strong> {model.contacts.phone}</div>
            </div>
          </section>

          <section className="pdf-sheet__section">
            <h4>2. Products ({model.products.length})</h4>
            {model.products.length > 0 ? (
              <table className="pdf-sheet__table">
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Price</th>
                    <th>Orig.</th>
                    <th>Disc.</th>
                    <th>Curr.</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {model.products.map((p, idx) => (
                    <tr key={idx}>
                      <td>{p.title}</td>
                      <td>{p.price}</td>
                      <td>{p.originalPrice}</td>
                      <td>{p.discountPrice}</td>
                      <td>{p.currency}</td>
                      <td>{p.availability}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="pdf-sheet__muted">No products observed on scanned pages.</p>
            )}
          </section>

          <section className="pdf-sheet__section">
            <h4>3. Technology &amp; Marketing Signals</h4>
            <table className="pdf-sheet__table">
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Signal</th>
                  <th>Status</th>
                  <th>Confidence</th>
                  <th>Qualification</th>
                </tr>
              </thead>
              <tbody>
                {model.techObservations.map((t, idx) => (
                  <tr key={idx}>
                    <td>{t.category}</td>
                    <td>{t.name}</td>
                    <td>{t.status}</td>
                    <td>{t.confidence}</td>
                    <td>{t.qualification}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="pdf-sheet__section">
            <h4>4. Fit Score &amp; Narrative</h4>
            {model.fitScore ? (
              <p className="pdf-sheet__copy">
                <strong>Score:</strong> {model.fitScore.score} / {model.fitScore.maxScore} ({model.fitScore.rating}) ·{' '}
                <strong>Coverage:</strong> {model.fitScore.coveragePct} ·{' '}
                <strong>Rule Version:</strong> {model.fitScore.version}
              </p>
            ) : (
              <p className="pdf-sheet__muted">Deterministic score unavailable (D4 backend score pending).</p>
            )}
            <p className="pdf-sheet__copy">
              <strong>{model.narrative ? model.narrative.modeLabel : 'Narrative'}:</strong>{' '}
              {model.narrative ? model.narrative.summary : 'No backend narrative included.'}
            </p>
          </section>

          <section className="pdf-sheet__section">
            <h4>5. Evidence Sources ({model.evidenceRecords.length})</h4>
            {model.evidenceRecords.length > 0 ? (
              <table className="pdf-sheet__table">
                <thead>
                  <tr>
                    <th>Field</th>
                    <th>Value</th>
                    <th>Status</th>
                    <th>Method</th>
                    <th>Confidence</th>
                    <th>Source URL</th>
                  </tr>
                </thead>
                <tbody>
                  {model.evidenceRecords.map((ev, idx) => (
                    <tr key={idx}>
                      <td><code>{ev.field}</code></td>
                      <td>{ev.value}</td>
                      <td>{ev.status}</td>
                      <td>{ev.method}</td>
                      <td>{ev.confidence}</td>
                      <td>
                        {ev.sourceUrl !== '—' ? (
                          <a href={ev.sourceUrl} target="_blank" rel="noopener noreferrer">
                            {ev.sourceUrl} <IconExternalLink size={10} />
                          </a>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="pdf-sheet__muted">No evidence records attached.</p>
            )}
          </section>

          <section className="pdf-sheet__section">
            <h4>6. Limitations &amp; Unknowns</h4>
            <ul className="pdf-sheet__list">
              {model.limitations.map((lim, idx) => (
                <li key={idx}>{lim}</li>
              ))}
            </ul>
          </section>
        </div>
      </div>
    </div>
  );
}
