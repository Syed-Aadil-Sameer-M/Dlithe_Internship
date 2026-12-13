import SectionCard from '../common/SectionCard.jsx';
import StatusBadge from '../common/StatusBadge.jsx';
import { IconAlert, IconInfo, IconLightbulb } from '../common/Icons.jsx';
import './AiNarrativeSection.css';

/**
 * Day 12: Marketing-Gap Narrative & Scan Limitations component.
 * Displays validated backend AI narrative or deterministic fallback verbatim.
 * Never generates unsupported conclusions or interprets "Not observed" as "Not installed".
 */
export default function AiNarrativeSection({ narrative }) {
  if (!narrative) {
    return (
      <SectionCard
        id="ai-narrative"
        title="Marketing-Gap Narrative & Limitations"
        description="Evidence-grounded outreach summary and public crawl limitations."
        icon={IconLightbulb}
        badge={<StatusBadge status="Unavailable" label="Narrative Pending" />}
      >
        <div className="narrative-notice" role="note">
          <IconInfo size={14} />
          <div>
            <strong>Based on scanned public pages:</strong> No narrative or deterministic
            fallback output was included in this backend response. The frontend does not generate
            independent marketing claims.
          </div>
        </div>
      </SectionCard>
    );
  }

  const isFallback = Boolean(narrative.is_fallback);
  const summaryText = narrative.summary || narrative.fallback_text || null;
  const gaps = Array.isArray(narrative.marketing_gaps) ? narrative.marketing_gaps : [];
  const limitations = Array.isArray(narrative.limitations) ? narrative.limitations : [];
  const scopeNote =
    narrative.scope_note ||
    'Based on scanned public pages only; unseen tools are marked Not observed, never Not installed.';

  const badgeLabel =
    narrative.status === 'Blocked'
      ? 'Blocked'
      : isFallback
        ? 'Deterministic Fallback'
        : 'AI Narrative';

  const badgeStatus =
    narrative.status === 'Blocked'
      ? 'Blocked'
      : isFallback
        ? 'Unverified'
        : 'Found';

  return (
    <SectionCard
      id="ai-narrative"
      title="Marketing-Gap Narrative & Limitations"
      description="Evidence-grounded analysis constrained strictly to validated observations."
      icon={IconLightbulb}
      badge={
        <div className="narrative-badges">
          {narrative.model_used && (
            <span className="narrative-model-pill">{narrative.model_used}</span>
          )}
          <StatusBadge status={badgeStatus} label={badgeLabel} />
        </div>
      }
    >
      <div className="narrative-layout">
        {/* Prominent public-page scope banner */}
        <div className="narrative-scope-banner" role="note">
          <IconInfo size={14} />
          <span>{scopeNote}</span>
        </div>

        {/* Summary or Deterministic Fallback text */}
        <div className="narrative-summary-box">
          <span className="narrative-box-label">
            {isFallback ? 'Deterministic Template Summary' : 'Validated AI Summary'}
          </span>
          <p className="narrative-summary-text">
            {summaryText || 'No summary text was provided by the backend.'}
          </p>
        </div>

        {/* Evidence-referenced marketing gap items */}
        {gaps.length > 0 && (
          <div className="narrative-section">
            <h3 className="narrative-subheading">Evidenced Marketing Observations</h3>
            <ul className="narrative-gap-list">
              {gaps.map((gap, idx) => (
                <li key={gap.area || idx} className="narrative-gap-item">
                  <div className="narrative-gap-item__top">
                    <strong>{gap.area || 'Observation'}</strong>
                    <StatusBadge status={gap.status || 'Not observed'} />
                  </div>
                  <p className="narrative-gap-item__text">{gap.observation}</p>
                  {gap.evidence_ref && (
                    <span className="narrative-gap-item__ref">
                      Evidence Ref: <code>{gap.evidence_ref}</code>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Scan Limitations & Unknown Caveats */}
        <div className="narrative-limitations">
          <h3 className="narrative-subheading">
            <IconAlert size={13} />
            <span>Scan Limitations &amp; Caveats</span>
          </h3>
          <ul className="narrative-limitations-list">
            {limitations.length > 0 ? (
              limitations.map((lim, idx) => <li key={idx}>{lim}</li>)
            ) : (
              <li>
                Observations apply only to publicly accessible pages visited during the bounded crawl.
                &ldquo;Not observed&rdquo; does not indicate a feature is not installed.
              </li>
            )}
          </ul>
        </div>
      </div>
    </SectionCard>
  );
}
