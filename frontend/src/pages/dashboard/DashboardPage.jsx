import { useNavigate } from 'react-router-dom';
import IntroSection from './IntroSection.jsx';
import HowItWorks from './HowItWorks.jsx';
import ResearchStatus from './ResearchStatus.jsx';
import SectionCard from '../../components/common/SectionCard.jsx';
import SearchBar from '../../components/common/SearchBar.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import FitScoreSection from '../../components/analysis/FitScoreSection.jsx';
import AiNarrativeSection from '../../components/analysis/AiNarrativeSection.jsx';
import {
  IconBolt,
  IconBookmark,
  IconClock,
  IconCpu,
  IconFileText,
  IconInfo,
  IconLightbulb,
  IconPackage,
  IconRefresh,
  IconSearch,
  IconShield,
  IconStore,
} from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import { REFERENCE_STORE_FIXTURES } from '../../services/mockApi.js';
import './DashboardPage.css';

const INTRO = {
  eyebrow: 'E-Commerce Intelligence',
  title: 'Research an Online Store',
  description:
    'Enter a store name or website URL to run a safe, bounded crawl of public pages and extract verified e-commerce signals, products, fit score, and technology fingerprints.',
  note: 'Public page inspection only · Respects access restrictions · Evidence backed',
};

const STEPS = [
  {
    id: 'step-1',
    title: '1. Enter Store URL',
    description: 'Provide an e-commerce website URL or brand name for safe reachability validation.',
    icon: IconStore,
  },
  {
    id: 'step-2',
    title: '2. Bounded Extraction',
    description: 'Public pages are scanned for JSON-LD data, platform fingerprints, and marketing tools.',
    icon: IconBolt,
  },
  {
    id: 'step-3',
    title: '3. Evidence & Reports',
    description: 'Inspect verified observations, fit score, narrative, and export JSON, XLSX, and PDF.',
    icon: IconLightbulb,
  },
];

export default function DashboardPage() {
  const navigate = useNavigate();
  const {
    storeInput,
    setStoreInput,
    error,
    setError,
    loading,
    researchStatus,
    result,
    jobId,
    jobInfo,
    isApiConfigured,
    handleSearch,
    handleReset,
    retryLastSearch,
    loadReferenceFixture,
  } = useResearch();

  const storeName = result?.store?.name || result?.base_url || 'Store';
  const hasProducts = Array.isArray(result?.products) && result.products.length > 0;
  const platformName = result?.platform?.name || 'Not observed';
  const hasScore = typeof result?.fit_score?.score === 'number';

  return (
    <div className="dashboard-page">
      {/* Intro hero banner */}
      <IntroSection {...INTRO} />

      {/* Main search panel */}
      <SectionCard
        id="search-panel"
        title="Research an E-Commerce Store"
        description="Enter a store name or domain (e.g. allbirds.com or https://store.example.com) to begin evidence collection."
        icon={IconSearch}
        badge={
          <span className={`badge ${isApiConfigured ? 'badge--found' : 'badge--unverified'}`}>
            {isApiConfigured ? 'Live API Mode' : 'Offline Mock Mode'}
          </span>
        }
        actions={
          result && (
            <button
              type="button"
              className="button button--secondary button--sm"
              onClick={handleReset}
            >
              <IconRefresh size={13} />
              <span>New Search</span>
            </button>
          )
        }
      >
        <SearchBar
          id="store-input"
          label="Store Name or Website URL"
          placeholder="Example: https://example.com"
          buttonLabel="Research Store"
          helperText="Only publicly accessible pages are scanned. Anti-bot protected or login-gated sites will not be bypassed."
          errorText="Please enter a store name or website URL."
          value={storeInput}
          onChange={(e) => {
            setStoreInput(e.target.value);
            if (error) setError('');
          }}
          onSubmit={handleSearch}
          loading={loading}
          error={error}
        />

        {/* Real-time research & job polling status component */}
        <ResearchStatus
          status={researchStatus}
          jobId={jobId}
          jobInfo={jobInfo}
          errorMessage={error && (researchStatus === 'failed' || researchStatus === 'unavailable' || researchStatus === 'blocked') ? error : null}
          onRetry={retryLastSearch}
        />

        {/* Offline Reference Fixtures Bar (ONLY rendered when API is not configured) */}
        {!isApiConfigured && (
          <div className="reference-fixtures-bar" role="region" aria-label="Reference mock store fixtures">
            <div className="reference-fixtures-bar__label">
              <IconInfo size={13} />
              <span>Offline Reference Fixtures (Testing Only):</span>
            </div>
            <div className="reference-fixtures-bar__actions">
              {REFERENCE_STORE_FIXTURES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="reference-chip"
                  onClick={() => loadReferenceFixture(item.id)}
                  disabled={loading}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        )}
      </SectionCard>

      {/* If research is complete, show integrated Overview, Fit Score, and Narrative */}
      {result ? (
        <>
          <SectionCard
            id="research-overview"
            title="Extracted Research Overview"
            description={`Extraction summary for ${storeName}. Open dedicated sections from the sidebar or cards below.`}
            icon={IconStore}
            badge={<StatusBadge status={result.status || result.platform?.status || 'Found'} />}
          >
            <div className="overview-grid">
              <div
                className="overview-card"
                onClick={() => navigate('/store-profile')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && navigate('/store-profile')}
              >
                <div className="overview-card__header">
                  <span className="overview-card__icon"><IconStore size={15} /></span>
                  <span className="overview-card__label">Store Profile</span>
                </div>
                <p className="overview-card__val">{storeName}</p>
                <span className="overview-card__link">View Profile &amp; Scope &rarr;</span>
              </div>

              <div
                className="overview-card"
                onClick={() => navigate('/products')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && navigate('/products')}
              >
                <div className="overview-card__header">
                  <span className="overview-card__icon"><IconPackage size={15} /></span>
                  <span className="overview-card__label">Products &amp; Pricing</span>
                </div>
                <p className="overview-card__val">
                  {hasProducts ? `${result.products.length} Products Observed` : '0 Products Observed'}
                </p>
                <span className="overview-card__link">View Products Table &rarr;</span>
              </div>

              <div
                className="overview-card"
                onClick={() => navigate('/platform-tech')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && navigate('/platform-tech')}
              >
                <div className="overview-card__header">
                  <span className="overview-card__icon"><IconCpu size={15} /></span>
                  <span className="overview-card__label">Platform &amp; Signals</span>
                </div>
                <p className="overview-card__val">{platformName}</p>
                <span className="overview-card__link">View Tech &amp; Marketing &rarr;</span>
              </div>

              <div
                className="overview-card"
                onClick={() => navigate('/evidence-contacts')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && navigate('/evidence-contacts')}
              >
                <div className="overview-card__header">
                  <span className="overview-card__icon"><IconShield size={15} /></span>
                  <span className="overview-card__label">Evidence &amp; Contacts</span>
                </div>
                <p className="overview-card__val">
                  {Array.isArray(result.evidence_records) ? `${result.evidence_records.length} Records` : 'Audit Trail'}
                </p>
                <span className="overview-card__link">View Evidence Log &rarr;</span>
              </div>

              <div
                className="overview-card"
                onClick={() => navigate('/reports')}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === 'Enter' && navigate('/reports')}
              >
                <div className="overview-card__header">
                  <span className="overview-card__icon"><IconFileText size={15} /></span>
                  <span className="overview-card__label">Exports &amp; Reports</span>
                </div>
                <p className="overview-card__val">
                  {hasScore ? `Score ${result.fit_score.score} · Templates Ready` : 'JSON & Report Templates'}
                </p>
                <span className="overview-card__link">Download Reports &rarr;</span>
              </div>
            </div>
          </SectionCard>

          {/* Day 11: Deterministic Fit Score & Coverage Breakdown */}
          <FitScoreSection fitScore={result.fit_score} />

          {/* Day 12: Validated Narrative / Deterministic Fallback & Limitations */}
          <AiNarrativeSection narrative={result.narrative} />
        </>
      ) : (
        /* When idle / no research run yet */
        <>
          <HowItWorks title="How Research Works" steps={STEPS} />

          <div className="content-grid content-grid--two">
            <SectionCard id="recent-research" title="Recent Research" icon={IconClock}>
              <EmptyState
                icon={IconClock}
                title="No recent store searches"
                description="Stores you research during this session will be recorded here for fast access."
              />
            </SectionCard>

            <SectionCard id="saved-stores" title="Saved Stores" icon={IconBookmark}>
              <EmptyState
                icon={IconBookmark}
                title="No saved stores yet"
                description="Save high-priority e-commerce leads to review their marketing signals later."
              />
            </SectionCard>
          </div>
        </>
      )}
    </div>
  );
}
