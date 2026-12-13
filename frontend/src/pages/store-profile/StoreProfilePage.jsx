import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconAlert, IconClock, IconExternalLink, IconStore } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './StoreProfilePage.css';

function formatScopeTimestamp(ts) {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toISOString().replace('T', ' ').substring(0, 19) + ' UTC';
}

function formatScopeUrlLabel(url) {
  if (!url) return '—';
  try {
    const parsed = new URL(url);
    return `${parsed.pathname || '/'}${parsed.search || ''}`;
  } catch {
    return String(url);
  }
}

function formatOptionalMetric(fieldObj) {
  if (!fieldObj || typeof fieldObj !== 'object') return null;
  if (fieldObj.value === null || fieldObj.value === undefined) return '—';
  return String(fieldObj.value);
}

/** Displays verified store metadata, field statuses, scan scope, and records analyzed. */
export default function StoreProfilePage({ profile: propProfile }) {
  const navigate = useNavigate();
  const { result } = useResearch();
  const profile = propProfile || result;

  if (!profile) {
    return (
      <SectionCard
        id="store-profile"
        title="Store Profile"
        description="Overview of identified website and public extraction scope."
        icon={IconStore}
      >
        <EmptyState
          icon={IconStore}
          title="No store profile available yet"
          description="Enter a store name or domain on the Dashboard to inspect its verified store profile and metadata."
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

  const isMock = Boolean(profile.isMock);
  const isBlocked =
    profile.status === 'blocked' ||
    profile.status === 'Blocked' ||
    profile.platform?.status === 'Blocked';

  const storeName = profile.store?.name || profile.storeName || '—';
  const websiteUrl = profile.base_url || profile.storeUrl || '';
  const aboutText = profile.store?.about;
  const recordsAnalyzed = profile.records_analyzed;

  const categoryInfo = profile.store?.category;
  const countryInfo = profile.store?.country;
  const productCountInfo = profile.store?.product_count;
  const priceRangeInfo = profile.store?.price_range;
  const hasExtendedBasics = Boolean(categoryInfo || countryInfo || productCountInfo || priceRangeInfo);

  const scanScope = profile.scan_scope;
  const scannedPages = Array.isArray(scanScope?.pages) ? scanScope.pages : [];

  return (
    <div className="store-profile-stack">
      <SectionCard
        id="store-profile"
        title="Store Profile"
        description="Overview of identified website and public extraction scope."
        icon={IconStore}
        badge={
          isMock ? (
            <span className="badge badge--unverified">Mock Preview</span>
          ) : (
            <span className="badge badge--found">Verified Profile</span>
          )
        }
      >
        <div className="store-profile-grid">
          {isMock && (
            <div className="store-profile__notice" role="note">
              <IconAlert size={13} />
              <span>
                <strong>Frontend Mock Data:</strong>{' '}
                {profile.mockNotice ||
                  'This is temporary sample data for UI development. It does not represent live crawler extraction.'}
              </span>
            </div>
          )}

          {isBlocked && (
            <div
              className="store-profile__notice"
              style={{
                borderColor: 'var(--color-error-border)',
                backgroundColor: 'var(--color-error-bg)',
                color: 'var(--color-error)',
              }}
              role="alert"
            >
              <IconAlert size={13} />
              <span>
                <strong>Access Blocked:</strong> The target website could not be accessed due to bot detection or access restrictions. No private or protected content was accessed.
              </span>
            </div>
          )}

          <div className="store-profile__meta-list">
            <div className="store-profile__meta-item">
              <span className="store-profile__meta-label">Store Name</span>
              <span className="store-profile__meta-value">{storeName}</span>
            </div>

            <div className="store-profile__meta-item">
              <span className="store-profile__meta-label">Website URL</span>
              <span className="store-profile__meta-value">
                {websiteUrl ? (
                  <a href={websiteUrl} target="_blank" rel="noopener noreferrer">
                    <span>{websiteUrl}</span>
                    <IconExternalLink size={12} />
                  </a>
                ) : (
                  '—'
                )}
              </span>
            </div>

            <div className="store-profile__meta-item">
              <span className="store-profile__meta-label">Research Status</span>
              <span className="store-profile__meta-value">
                <StatusBadge status={profile.status || profile.platform?.status || 'Found'} />
              </span>
            </div>

            <div className="store-profile__meta-item">
              <span className="store-profile__meta-label">Records Analyzed</span>
              <span className="store-profile__meta-value">
                {recordsAnalyzed !== undefined && recordsAnalyzed !== null
                  ? recordsAnalyzed
                  : '—'}
              </span>
            </div>

            {hasExtendedBasics && (
              <>
                {categoryInfo && (
                  <div className="store-profile__meta-item">
                    <span className="store-profile__meta-label">Store Category</span>
                    <span className="store-profile__meta-value store-profile__meta-value--with-badge">
                      <span>{formatOptionalMetric(categoryInfo)}</span>
                      {categoryInfo.status && <StatusBadge status={categoryInfo.status} />}
                    </span>
                  </div>
                )}

                {countryInfo && (
                  <div className="store-profile__meta-item">
                    <span className="store-profile__meta-label">Country / Region</span>
                    <span className="store-profile__meta-value store-profile__meta-value--with-badge">
                      <span>{formatOptionalMetric(countryInfo)}</span>
                      {countryInfo.status && <StatusBadge status={countryInfo.status} />}
                    </span>
                    {countryInfo.note && (
                      <span className="store-profile__meta-note">{countryInfo.note}</span>
                    )}
                  </div>
                )}

                {productCountInfo && (
                  <div className="store-profile__meta-item">
                    <span className="store-profile__meta-label">Sampled Product Count</span>
                    <span className="store-profile__meta-value store-profile__meta-value--with-badge">
                      <span>{formatOptionalMetric(productCountInfo)}</span>
                      {productCountInfo.status && <StatusBadge status={productCountInfo.status} />}
                    </span>
                    {productCountInfo.note && (
                      <span className="store-profile__meta-note">{productCountInfo.note}</span>
                    )}
                  </div>
                )}

                {priceRangeInfo && (
                  <div className="store-profile__meta-item">
                    <span className="store-profile__meta-label">Observed Price Range</span>
                    <span className="store-profile__meta-value store-profile__meta-value--with-badge">
                      <span>
                        {priceRangeInfo.min !== null &&
                        priceRangeInfo.min !== undefined &&
                        priceRangeInfo.max !== null &&
                        priceRangeInfo.max !== undefined
                          ? `${priceRangeInfo.min} – ${priceRangeInfo.max} ${priceRangeInfo.currency || ''}`.trim()
                          : '—'}
                      </span>
                      {priceRangeInfo.status && <StatusBadge status={priceRangeInfo.status} />}
                    </span>
                  </div>
                )}
              </>
            )}

            <div className="store-profile__meta-item store-profile__meta-item--full">
              <span className="store-profile__meta-label">About Store</span>
              <span className="store-profile__meta-value store-profile__meta-value--about">
                {aboutText || 'Not observed'}
              </span>
            </div>
          </div>
        </div>
      </SectionCard>

      {/* Day 9: Scan Scope & Scanned Pages Section */}
      <SectionCard
        id="scan-scope"
        title="Scan Scope & Scanned Pages"
        description="Bounded public-page crawl window and status per visited page."
        icon={IconClock}
        badge={
          scanScope?.pages_scanned_count !== undefined && scanScope?.pages_scanned_count !== null ? (
            <span className="badge badge--not-observed">
              {scanScope.pages_scanned_count}
              {scanScope.max_pages ? ` / ${scanScope.max_pages}` : ''} Pages Scanned
            </span>
          ) : (
            <span className="badge badge--not-observed">Scope Pending</span>
          )
        }
      >
        {scanScope ? (
          <div className="scan-scope">
            <div className="scan-scope__summary">
              {scanScope.scope_note && (
                <p className="scan-scope__note">{scanScope.scope_note}</p>
              )}
              {scanScope.observation_window && (
                <p className="scan-scope__window">
                  <strong>Observation Window:</strong> <code>{scanScope.observation_window}</code>
                </p>
              )}
            </div>

            {scannedPages.length > 0 ? (
              <div className="scan-scope__table-wrap">
                <table className="scan-scope__table">
                  <thead>
                    <tr>
                      <th scope="col">Page Type</th>
                      <th scope="col">Scanned Page URL</th>
                      <th scope="col">Status</th>
                      <th scope="col">Observed At</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scannedPages.map((pg, idx) => (
                      <tr key={pg.url ? `${pg.url}-${idx}` : idx}>
                        <td className="scan-scope__type">{pg.page_type || 'page'}</td>
                        <td className="scan-scope__url">
                          {pg.url ? (
                            <a
                              href={pg.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={pg.url}
                            >
                              <span>{formatScopeUrlLabel(pg.url)}</span>
                              <IconExternalLink size={11} />
                            </a>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td>
                          <StatusBadge status={pg.status || 'Not observed'} />
                        </td>
                        <td className="scan-scope__time">
                          {formatScopeTimestamp(pg.observed_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="scan-scope__empty-text">
                No individual scanned page records were attached to this response.
              </p>
            )}
          </div>
        ) : (
          <p className="scan-scope__empty-text">
            Based on scanned public pages. Detailed per-page scan scope metadata was not provided in this payload.
          </p>
        )}
      </SectionCard>
    </div>
  );
}
