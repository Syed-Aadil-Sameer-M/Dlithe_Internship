import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconAlert, IconExternalLink, IconStore } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './StoreProfilePage.css';

/** Displays verified store metadata, field statuses, and records analyzed according to DEV3 contract. */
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

  return (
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

          <div className="store-profile__meta-item store-profile__meta-item--full">
            <span className="store-profile__meta-label">About Store</span>
            <span className="store-profile__meta-value store-profile__meta-value--about">
              {aboutText || 'Not observed'}
            </span>
          </div>
        </div>
      </div>
    </SectionCard>
  );
}
