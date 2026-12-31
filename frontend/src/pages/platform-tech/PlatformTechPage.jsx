import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconCpu } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './PlatformTechPage.css';

/** Displays detected e-commerce platform and verified indicators according to DEV3 contract. */
export default function PlatformTechPage({ platform: propPlatform }) {
  const navigate = useNavigate();
  const { result } = useResearch();

  const platform = propPlatform !== undefined ? propPlatform : result?.platform;
  const hasPlatform = Boolean(
    platform && (platform.name || platform.status || (Array.isArray(platform.indicators) && platform.indicators.length > 0))
  );

  if (!result && propPlatform === undefined) {
    return (
      <SectionCard
        id="technologies"
        title="Platform & Technology"
        description="Deterministic platform fingerprints detected from public HTML, script tags, and resource paths."
        icon={IconCpu}
      >
        <EmptyState
          icon={IconCpu}
          title="No platform signals available yet"
          description="Enter a store name or website URL on the Dashboard to detect the e-commerce platform and technical signatures."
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

  const platformName = platform?.name || (platform?.status === 'Blocked' ? 'Blocked' : 'Not observed');
  const platformStatus = platform?.status || (platform?.name ? 'Found' : 'Not observed');
  const confidence = platform?.confidence;
  const indicators = Array.isArray(platform?.indicators) ? platform.indicators : [];

  return (
    <SectionCard
      id="technologies"
      title="E-Commerce Platform & Technologies"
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
          <div className="platform-card">
            <div className="platform-card__header">
              <div className="platform-card__main">
                <span className="platform-card__label">Detected Platform</span>
                <h3 className="platform-card__name">{platformName}</h3>
              </div>
              <div className="platform-card__meta">
                {confidence !== undefined && confidence !== null && (
                  <span className="platform-card__confidence">
                    {typeof confidence === 'number'
                      ? `${Math.round(confidence * 100)}% Confidence`
                      : confidence}
                  </span>
                )}
                <StatusBadge status={platformStatus} />
              </div>
            </div>

            <div className="platform-card__indicators-section">
              <span className="platform-card__indicators-label">Observed Indicators & Signatures:</span>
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
          </div>

          <p className="tech-disclaimer">
            * Note: &ldquo;Not observed&rdquo; means no public platform signature was found in the visited pages;
            it does not guarantee the store does not utilize an e-commerce platform.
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
  );
}
