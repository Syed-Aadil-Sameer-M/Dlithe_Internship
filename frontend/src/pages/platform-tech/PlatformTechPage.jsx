import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import {
  IconBolt,
  IconCpu,
  IconExternalLink,
  IconInfo,
  IconMail,
  IconTag,
} from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './PlatformTechPage.css';

function formatConfidence(conf) {
  if (conf === undefined || conf === null) return null;
  if (typeof conf === 'number') {
    const pct = conf >= 0 && conf <= 1 ? Math.round(conf * 100) : Math.round(conf);
    return `${pct}% Confidence`;
  }
  return String(conf);
}

function getQualificationNote(status, customQualification) {
  if (customQualification) return customQualification;
  const norm = String(status || '').trim().toLowerCase();
  if (norm === 'unverified') {
    return 'Possible detection based on heuristic/script marker — not a confirmed installation.';
  }
  if (norm === 'found') {
    return 'Observed in scanned public pages.';
  }
  if (norm === 'blocked') {
    return 'Access blocked before inspection could run.';
  }
  if (norm === 'unavailable') {
    return 'Target pages were unavailable during crawl.';
  }
  return 'Not observed in scanned public pages — does not prove the tool is not installed.';
}

function SignalItemCard({
  title,
  category,
  status,
  confidence,
  qualification,
  method,
  sourceUrl,
  indicators = [],
  evidenceItems = [],
  evidenceText,
}) {
  const effectiveStatus = status || 'Not observed';
  const norm = String(effectiveStatus).trim().toLowerCase();
  const isUnverified = norm === 'unverified';
  const confidenceText = formatConfidence(confidence);
  const qualText = getQualificationNote(effectiveStatus, qualification);

  return (
    <article
      className={`signal-card ${isUnverified ? 'signal-card--possible' : ''}`}
      data-status={norm}
    >
      <div className="signal-card__header">
        <div>
          {category && <span className="signal-card__category">{category}</span>}
          <h4 className="signal-card__title">{title}</h4>
        </div>
        <div className="signal-card__badges">
          {isUnverified && (
            <span className="signal-card__qual-pill">Possible Detection</span>
          )}
          {confidenceText && (
            <span className="platform-card__confidence">{confidenceText}</span>
          )}
          <StatusBadge status={effectiveStatus} />
        </div>
      </div>

      <p className="signal-card__qualification">{qualText}</p>

      {evidenceItems.length > 0 && (
        <ul className="signal-card__observations">
          {evidenceItems.map((obs, idx) => (
            <li key={`${obs}-${idx}`}>{obs}</li>
          ))}
        </ul>
      )}

      {evidenceText && (
        <p className="signal-card__evidence-text">
          <strong>Evidence:</strong> <code>{evidenceText}</code>
        </p>
      )}

      {Array.isArray(indicators) && indicators.length > 0 && (
        <div className="platform-card__indicators-list">
          {indicators.map((ind, idx) => (
            <code key={ind || idx} className="platform-indicator-tag">
              {ind}
            </code>
          ))}
        </div>
      )}

      {(method || sourceUrl) && (
        <div className="signal-card__footer">
          {method && (
            <span className="signal-card__meta">
              Method: <code>{method}</code>
            </span>
          )}
          {sourceUrl && (
            <a
              href={sourceUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="signal-card__source-link"
            >
              <span>Source Page</span>
              <IconExternalLink size={11} />
            </a>
          )}
        </div>
      )}
    </article>
  );
}

/**
 * Displays Day 10 Technology and Marketing Signals:
 * 1. E-commerce platform
 * 2. Marketing tools
 * 3. Review applications
 * 4. Signup forms
 * 5. Discount and offer observations
 * 6. SMS marketing observations
 */
export default function PlatformTechPage({
  platform: propPlatform,
  marketingTools: propMarketingTools,
  reviewApps: propReviewApps,
  marketingSignals: propMarketingSignals,
}) {
  const navigate = useNavigate();
  const { result } = useResearch();

  const platform = propPlatform !== undefined ? propPlatform : result?.platform;
  const marketingTools =
    propMarketingTools !== undefined
      ? propMarketingTools
      : Array.isArray(result?.marketing_tools)
        ? result.marketing_tools
        : [];
  const reviewApps =
    propReviewApps !== undefined
      ? propReviewApps
      : Array.isArray(result?.review_apps)
        ? result.review_apps
        : [];
  const marketingSignals =
    propMarketingSignals !== undefined
      ? propMarketingSignals
      : result?.marketing_signals || {};

  const hasPlatform = Boolean(
    platform &&
      (platform.name ||
        platform.status ||
        (Array.isArray(platform.indicators) && platform.indicators.length > 0)),
  );

  if (!result && propPlatform === undefined) {
    return (
      <SectionCard
        id="technologies"
        title="Platform & Technology Signals"
        description="Deterministic platform fingerprints and public marketing observations from scanned pages."
        icon={IconCpu}
      >
        <EmptyState
          icon={IconCpu}
          title="No platform signals available yet"
          description="Enter a store name or website URL on the Dashboard to detect the e-commerce platform and marketing signals."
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

  const platformName =
    platform?.name || (platform?.status === 'Blocked' ? 'Blocked' : 'Not observed');
  const platformStatus = platform?.status || (platform?.name ? 'Found' : 'Not observed');
  const confidence = platform?.confidence;
  const indicators = Array.isArray(platform?.indicators) ? platform.indicators : [];

  const signupForms = marketingSignals?.signup_forms;
  const discountOffers = marketingSignals?.discount_offers;
  const smsMarketing = marketingSignals?.sms_marketing;

  const isGlobalBlocked =
    result?.status === 'blocked' ||
    result?.status === 'Blocked' ||
    platformStatus === 'Blocked';
  const defaultSignalStatus = isGlobalBlocked ? 'Blocked' : 'Not observed';

  return (
    <div className="tech-page-stack">
      {/* 1. Core E-Commerce Platform */}
      <SectionCard
        id="technologies"
        title="E-Commerce Platform"
        description="Deterministic platform fingerprints detected from public HTML, script tags, and resource paths."
        icon={IconCpu}
        badge={
          <span className="badge badge--not-observed">
            {hasPlatform && platform?.name ? platform.name : '0 Signals'}
          </span>
        }
      >
        {hasPlatform ? (
          <>
            <div className={`platform-card ${platformStatus === 'Unverified' ? 'signal-card--possible' : ''}`}>
              <div className="platform-card__header">
                <div className="platform-card__main">
                  <span className="platform-card__label">Detected Platform</span>
                  <h3 className="platform-card__name">{platformName}</h3>
                </div>
                <div className="platform-card__meta">
                  {platformStatus === 'Unverified' && (
                    <span className="signal-card__qual-pill">Possible Detection</span>
                  )}
                  {confidence !== undefined && confidence !== null && (
                    <span className="platform-card__confidence">
                      {formatConfidence(confidence)}
                    </span>
                  )}
                  <StatusBadge status={platformStatus} />
                </div>
              </div>

              <p className="signal-card__qualification">
                {getQualificationNote(platformStatus, platform?.qualification)}
              </p>

              <div className="platform-card__indicators-section">
                <span className="platform-card__indicators-label">
                  Observed Indicators &amp; Signatures:
                </span>
                {indicators.length > 0 ? (
                  <div className="platform-card__indicators-list">
                    {indicators.map((ind, idx) => (
                      <code key={ind || idx} className="platform-indicator-tag">
                        {ind}
                      </code>
                    ))}
                  </div>
                ) : (
                  <span className="platform-card__no-indicators">
                    No public platform indicators observed in scanned pages.
                  </span>
                )}
              </div>

              {(platform?.method || platform?.source_url) && (
                <div className="signal-card__footer">
                  {platform.method && (
                    <span className="signal-card__meta">
                      Method: <code>{platform.method}</code>
                    </span>
                  )}
                  {platform.source_url && (
                    <a
                      href={platform.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="signal-card__source-link"
                    >
                      <span>Source Page</span>
                      <IconExternalLink size={11} />
                    </a>
                  )}
                </div>
              )}
            </div>

            <p className="tech-disclaimer">
              <IconInfo size={12} />
              <span>
                <strong>Based on scanned public pages:</strong> &ldquo;Not observed&rdquo; means no
                signature was observed during the crawl and does not prove non-use. Possible/Unverified
                detections are never treated as confirmed installations.
              </span>
            </p>
          </>
        ) : (
          <EmptyState
            icon={IconCpu}
            title="No platform signals observed"
            description="E-commerce platform fingerprints and DOM indicators will appear here once observed."
          />
        )}
      </SectionCard>

      {/* 2. Marketing Tools & 3. Review Applications */}
      <div className="tech-two-col">
        <SectionCard
          id="marketing-tools"
          title="Marketing Tools"
          description="Email marketing and CRM script/form markers observed on scanned pages."
          icon={IconMail}
          badge={
            <span className="badge badge--not-observed">
              {marketingTools.length > 0 ? `${marketingTools.length} Evaluated` : defaultSignalStatus}
            </span>
          }
        >
          {marketingTools.length > 0 ? (
            <div className="signal-list">
              {marketingTools.map((tool, idx) => (
                <SignalItemCard
                  key={`${tool.name || 'tool'}-${idx}`}
                  title={tool.name || 'Marketing Tool'}
                  category={tool.category}
                  status={tool.status}
                  confidence={tool.confidence}
                  qualification={tool.qualification}
                  method={tool.method}
                  sourceUrl={tool.source_url}
                  indicators={tool.indicators}
                />
              ))}
            </div>
          ) : (
            <SignalItemCard
              title="Email & Marketing Platforms"
              status={defaultSignalStatus}
              qualification={getQualificationNote(defaultSignalStatus)}
            />
          )}
        </SectionCard>

        <SectionCard
          id="review-apps"
          title="Review Applications"
          description="Product review widget and app markers (e.g. Yotpo, Judge.me, Okendo, Stamped)."
          icon={IconBolt}
          badge={
            <span className="badge badge--not-observed">
              {reviewApps.length > 0 ? `${reviewApps.length} Evaluated` : defaultSignalStatus}
            </span>
          }
        >
          {reviewApps.length > 0 ? (
            <div className="signal-list">
              {reviewApps.map((app, idx) => (
                <SignalItemCard
                  key={`${app.name || 'review-app'}-${idx}`}
                  title={app.name || 'Review Application'}
                  status={app.status}
                  confidence={app.confidence}
                  qualification={app.qualification}
                  method={app.method}
                  sourceUrl={app.source_url}
                  indicators={app.indicators}
                />
              ))}
            </div>
          ) : (
            <SignalItemCard
              title="Customer Review Applications"
              status={defaultSignalStatus}
              qualification={getQualificationNote(defaultSignalStatus)}
            />
          )}
        </SectionCard>
      </div>

      {/* 4. Signup Forms, 5. Discount & Offers, 6. SMS Marketing Observations */}
      <SectionCard
        id="behavioral-marketing-signals"
        title="Signup Forms, Discount Offers & SMS Observations"
        description="Dynamic and DOM observations gathered from scanned public pages within bounded crawl limits."
        icon={IconTag}
      >
        <div className="signal-three-col">
          <SignalItemCard
            title="Signup Forms & Modals"
            category="Lead Capture"
            status={signupForms?.status || defaultSignalStatus}
            confidence={signupForms?.confidence}
            qualification={signupForms?.qualification}
            method={signupForms?.method}
            sourceUrl={signupForms?.source_url}
            evidenceItems={
              Array.isArray(signupForms?.observed_types) ? signupForms.observed_types : []
            }
            evidenceText={signupForms?.evidence}
          />

          <SignalItemCard
            title="Discount & Offer Signals"
            category="Promotions"
            status={discountOffers?.status || defaultSignalStatus}
            confidence={discountOffers?.confidence}
            qualification={discountOffers?.qualification}
            method={discountOffers?.method}
            sourceUrl={discountOffers?.source_url}
            evidenceItems={
              Array.isArray(discountOffers?.observed_offers) ? discountOffers.observed_offers : []
            }
            evidenceText={discountOffers?.evidence}
          />

          <SignalItemCard
            title="SMS Marketing Observations"
            category="SMS Lifecycle"
            status={smsMarketing?.status || defaultSignalStatus}
            confidence={smsMarketing?.confidence}
            qualification={smsMarketing?.qualification}
            method={smsMarketing?.method}
            sourceUrl={smsMarketing?.source_url}
            indicators={Array.isArray(smsMarketing?.providers) ? smsMarketing.providers : []}
            evidenceText={smsMarketing?.evidence}
          />
        </div>
      </SectionCard>
    </div>
  );
}
