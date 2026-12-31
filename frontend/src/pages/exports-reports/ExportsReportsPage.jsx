import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconDownload, IconFileText } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './ExportsReportsPage.css';

/** Report export action cards for JSON, Excel, and PDF. */
export default function ExportsReportsPage({ profile: propProfile, onDownloadJson: propOnDownload }) {
  const navigate = useNavigate();
  const { result, handleDownloadJson } = useResearch();

  const profile = propProfile !== undefined ? propProfile : result;
  const onDownloadJson = propOnDownload || handleDownloadJson;
  const isAvailable = Boolean(profile);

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
      description="Download structured research data and outreach reports directly from the verified store profile."
      icon={IconFileText}
    >
      <div className="reports-grid">
        {/* JSON Export */}
        <div className="report-export-card">
          <div className="report-export-card__top">
            <div>
              <h3 className="report-export-card__title">JSON Profile</h3>
              <p className="report-export-card__desc">
                Download the persisted profile payload, including evidence records and status flags.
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
                Multi-tab workbook containing store basics, products, tech signals, and contacts.
              </p>
            </div>
            <span className="badge badge--not-observed">Pending D5 report service</span>
          </div>
          <button
            type="button"
            className="button button--secondary"
            disabled
            title="Excel export will be enabled after the D5 report-service handoff is verified."
          >
            <IconDownload size={14} />
            <span>Export Excel</span>
          </button>
        </div>

        {/* PDF Executive Summary */}
        <div className="report-export-card">
          <div className="report-export-card__top">
            <div>
              <h3 className="report-export-card__title">PDF Brief</h3>
              <p className="report-export-card__desc">
                Formatted one-pager with store summary, marketing gaps, and evidence links.
              </p>
            </div>
            <span className="badge badge--not-observed">Pending D5 report service</span>
          </div>
          <button
            type="button"
            className="button button--secondary"
            disabled
            title="PDF export will be enabled after the D5 report-service handoff is verified."
          >
            <IconDownload size={14} />
            <span>Export PDF</span>
          </button>
        </div>
      </div>
    </SectionCard>
  );
}
