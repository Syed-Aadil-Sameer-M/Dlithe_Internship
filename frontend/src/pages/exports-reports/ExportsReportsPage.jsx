import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconDownload, IconFileText, IconInfo } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import { downloadXlsxTemplate } from '../../reports/xlsxReportTemplate.js';
import ReportPreviewModal from '../../reports/ReportPreviewModal.jsx';
import './ExportsReportsPage.css';

/** Report export action cards for JSON, Excel (.xlsx prototype), and PDF brief template. */
export default function ExportsReportsPage({ profile: propProfile, onDownloadJson: propOnDownload }) {
  const navigate = useNavigate();
  const { result, handleDownloadJson } = useResearch();
  const [previewOpen, setPreviewOpen] = useState(false);
  const [exportStatusMessage, setExportStatusMessage] = useState('');

  const profile = propProfile !== undefined ? propProfile : result;
  const onDownloadJson = propOnDownload || handleDownloadJson;
  const isAvailable = Boolean(profile);

  const hasBackendXlsxRoute = Boolean(profile?.export_urls?.xlsx);
  const hasBackendPdfRoute = Boolean(profile?.export_urls?.pdf);

  function handleDownloadXlsx() {
    if (!profile) return;
    if (hasBackendXlsxRoute) {
      window.open(profile.export_urls.xlsx, '_blank', 'noopener,noreferrer');
      return;
    }
    const filename = downloadXlsxTemplate(profile);
    if (filename) {
      setExportStatusMessage(
        `Generated client-side XLSX prototype (${filename}). Note: Live server-side export route (D1 Week 3) is pending integration.`
      );
    }
  }

  function handleOpenPdfPreview() {
    if (!profile) return;
    if (hasBackendPdfRoute) {
      window.open(profile.export_urls.pdf, '_blank', 'noopener,noreferrer');
      return;
    }
    setPreviewOpen(true);
  }

  if (!profile) {
    return (
      <SectionCard
        id="reports"
        title="Reports & Exports"
        description="Download structured research data and outreach reports directly from the verified store profile."
        icon={IconFileText}
      >
        <EmptyState
          icon={IconFileText}
          title="No research export available yet"
          description="Enter a store name or domain on the Dashboard to generate exportable JSON, Excel and PDF reports."
        >
          <button
            type="button"
            className="button button--primary button--sm"
            onClick={() => navigate('/dashboard')}
            style={{ marginTop: '8px' }}
          >
            Go to Dashboard
          </button>
        </EmptyState>
      </SectionCard>
    );
  }

  return (
    <SectionCard
      id="reports"
      title="Research Reports & Exports"
      description="Download structured research data and single-store XLSX/PDF report templates."
      icon={IconFileText}
    >
      <div className="exports-stack">
        <div className="exports-integration-note" role="note">
          <IconInfo size={14} />
          <div>
            <strong>Export Integration Status:</strong> JSON profile export uses the exact active payload.
            Multi-sheet <code>.xlsx</code> and printable PDF brief templates preserve all Day 13 fields,
            statuses, score coverage, and limitations as frontend prototypes while D1 server export routes
            (<code>GET /stores/&#123;store_id&#125;/export</code>) remain scheduled for Week 3.
          </div>
        </div>

        {exportStatusMessage && (
          <p className="exports-feedback" role="status">
            {exportStatusMessage}
          </p>
        )}

        <div className="reports-grid">
          {/* JSON Export */}
          <div className="report-export-card">
            <div className="report-export-card__top">
              <div>
                <h3 className="report-export-card__title">JSON Profile</h3>
                <p className="report-export-card__desc">
                  Full structured data payload including all evidence records, statuses, and score breakdown.
                </p>
              </div>
              <span className="badge badge--found">Ready</span>
            </div>
            <button
              type="button"
              className="button button--primary"
              onClick={onDownloadJson}
              disabled={!isAvailable}
            >
              <IconDownload size={14} />
              <span>Download JSON</span>
            </button>
          </div>

          {/* Excel Export */}
          <div className="report-export-card">
            <div className="report-export-card__top">
              <div>
                <h3 className="report-export-card__title">Excel Report (.xlsx)</h3>
                <p className="report-export-card__desc">
                  5-sheet template workbook: Overview &amp; Scope, Products, Tech &amp; Marketing, Score &amp; Narrative, and Evidence.
                </p>
              </div>
              <span className="badge badge--unverified">
                {hasBackendXlsxRoute ? 'Live Route Ready' : 'Prototype · D1 Pending'}
              </span>
            </div>
            <button
              type="button"
              className="button button--secondary"
              onClick={handleDownloadXlsx}
              disabled={!isAvailable}
              title={
                hasBackendXlsxRoute
                  ? 'Download server-generated XLSX report'
                  : 'Download frontend 5-sheet XLSX prototype (D1 server export route pending Week 3)'
              }
            >
              <IconDownload size={14} />
              <span>{hasBackendXlsxRoute ? 'Download Excel' : 'Download .xlsx Template'}</span>
            </button>
          </div>

          {/* PDF Executive Summary */}
          <div className="report-export-card">
            <div className="report-export-card__top">
              <div>
                <h3 className="report-export-card__title">PDF Brief</h3>
                <p className="report-export-card__desc">
                  Formatted single-store report preserving unknown statuses, score coverage, narrative, and source URLs.
                </p>
              </div>
              <span className="badge badge--unverified">
                {hasBackendPdfRoute ? 'Live Route Ready' : 'Prototype · D1 Pending'}
              </span>
            </div>
            <button
              type="button"
              className="button button--secondary"
              onClick={handleOpenPdfPreview}
              disabled={!isAvailable}
              title={
                hasBackendPdfRoute
                  ? 'Download server-generated PDF brief'
                  : 'Open formatted PDF brief template preview (D1 server PDF route pending Week 3)'
              }
            >
              <IconFileText size={14} />
              <span>{hasBackendPdfRoute ? 'Download PDF' : 'Preview PDF Template'}</span>
            </button>
          </div>
        </div>
      </div>

      {previewOpen && (
        <ReportPreviewModal profile={profile} onClose={() => setPreviewOpen(false)} />
      )}
    </SectionCard>
  );
}
