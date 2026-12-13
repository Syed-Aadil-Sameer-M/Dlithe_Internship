import SectionCard from '../common/SectionCard.jsx';
import StatusBadge from '../common/StatusBadge.jsx';
import { IconAlert, IconCheck, IconInfo, IconShield } from '../common/Icons.jsx';
import './FitScoreSection.css';

/**
 * Day 11: Deterministic Fit Score & Explainable Breakdown component.
 * IMPORTANT: Strictly renders backend/D4 values verbatim. Never calculates or invents scores.
 */
export default function FitScoreSection({ fitScore }) {
  if (!fitScore) {
    return (
      <SectionCard
        id="fit-score"
        title="Explainable Fit Score"
        description="Deterministic, rule-based store evaluation owned by D4 scoring service."
        icon={IconShield}
        badge={<StatusBadge status="Unavailable" label="Score Pending" />}
      >
        <div className="score-insufficient" role="note">
          <IconInfo size={15} />
          <div>
            <strong>D4 Scoring Data Not Included in Response</strong>
            <p>
              No deterministic fit score payload was returned by the backend. Per D4/D5 contract
              rules, the frontend never computes or estimates fit scores locally.
            </p>
          </div>
        </div>
      </SectionCard>
    );
  }

  const maxScore = typeof fitScore.max_score === 'number' ? fitScore.max_score : 100;
  const hasNumericScore = typeof fitScore.score === 'number';
  const isSufficient = fitScore.sufficient_data !== false && hasNumericScore;
  const scoreVersion = fitScore.version || fitScore.score_version;
  const rating = fitScore.rating || (isSufficient ? 'Evaluated' : 'Insufficient Data');

  const coverage = fitScore.coverage || {};
  const coveragePct =
    typeof coverage.percentage === 'number' ? coverage.percentage : null;

  const contributing = Array.isArray(fitScore.contributing_criteria)
    ? fitScore.contributing_criteria
    : [];
  const excluded = Array.isArray(fitScore.excluded_criteria)
    ? fitScore.excluded_criteria
    : [];

  // SVG Ring math strictly for displaying the already-computed backend percentage
  const radius = 36;
  const circumference = 2 * Math.PI * radius;
  const ratio = hasNumericScore && maxScore > 0 ? Math.min(1, Math.max(0, fitScore.score / maxScore)) : 0;
  const strokeDashoffset = circumference * (1 - ratio);

  return (
    <SectionCard
      id="fit-score"
      title="Explainable Fit Score"
      description="Deterministic score, evidence coverage, contributing criteria, and excluded unknowns."
      icon={IconShield}
      badge={
        <div className="score-header-badges">
          {scoreVersion && (
            <span className="score-version-pill" title="D4 deterministic rule version">
              Rule {scoreVersion}
            </span>
          )}
          <StatusBadge
            status={isSufficient ? 'Found' : 'Unverified'}
            label={rating}
          />
        </div>
      }
    >
      <div className="fit-score-layout">
        {/* Top Summary: Score Visual + Coverage Bar */}
        <div className="fit-score__summary-grid">
          <div className="fit-score__dial-card">
            <div className="fit-score__ring-wrap" aria-label={hasNumericScore ? `Fit score ${fitScore.score} out of ${maxScore}` : 'Insufficient data for fit score'}>
              <svg className="fit-score__ring" viewBox="0 0 88 88" width="88" height="88" aria-hidden="true">
                <circle
                  className="fit-score__ring-track"
                  cx="44"
                  cy="44"
                  r={radius}
                />
                {isSufficient && (
                  <circle
                    className="fit-score__ring-fill"
                    cx="44"
                    cy="44"
                    r={radius}
                    strokeDasharray={circumference}
                    strokeDashoffset={strokeDashoffset}
                  />
                )}
              </svg>
              <div className="fit-score__ring-value">
                {isSufficient ? (
                  <>
                    <span className="fit-score__number">{fitScore.score}</span>
                    <span className="fit-score__max">/ {maxScore}</span>
                  </>
                ) : (
                  <span className="fit-score__na">N/A</span>
                )}
              </div>
            </div>
            <div className="fit-score__dial-meta">
              <span className="fit-score__dial-label">Deterministic Fit Score</span>
              <strong className="fit-score__dial-rating">{rating}</strong>
              <span className="fit-score__dial-note">
                Read verbatim from backend D4 scorer
              </span>
            </div>
          </div>

          <div className="fit-score__coverage-card">
            <div className="fit-score__coverage-top">
              <span className="fit-score__coverage-label">Evidence Coverage</span>
              <strong className="fit-score__coverage-pct">
                {coveragePct !== null ? `${coveragePct}%` : '—'}
              </strong>
            </div>

            {coveragePct !== null && (
              <div className="fit-score__coverage-bar" aria-hidden="true">
                <div
                  className="fit-score__coverage-fill"
                  style={{ width: `${Math.min(100, Math.max(0, coveragePct))}%` }}
                />
              </div>
            )}

            <div className="fit-score__coverage-stats">
              <span>
                Observed Criteria:{' '}
                <strong>
                  {coverage.observed_criteria ?? contributing.length}
                  {coverage.eligible_criteria !== undefined ? ` / ${coverage.eligible_criteria}` : ''}
                </strong>
              </span>
              <span>
                Excluded Unknowns: <strong>{coverage.excluded_count ?? excluded.length}</strong>
              </span>
            </div>
          </div>
        </div>

        {/* Insufficient Data Callout */}
        {!isSufficient && (
          <div className="score-insufficient" role="alert">
            <IconAlert size={15} />
            <div>
              <strong>Insufficient Data for Published Score</strong>
              <p>
                {fitScore.insufficient_reason ||
                  'Observed evidence coverage was below the required minimum threshold or site access was blocked. Unknown/unavailable fields were excluded rather than penalized as zero.'}
              </p>
            </div>
          </div>
        )}

        {/* Criteria Breakdown */}
        <div className="fit-score__criteria-grid">
          <div className="fit-score__criteria-col">
            <h3 className="fit-score__col-heading">
              <IconCheck size={13} />
              <span>Contributing Criteria ({contributing.length})</span>
            </h3>
            {contributing.length > 0 ? (
              <ul className="criteria-list">
                {contributing.map((item, idx) => (
                  <li key={item.criterion || idx} className="criteria-item">
                    <div className="criteria-item__top">
                      <span className="criteria-item__label">{item.label || item.criterion}</span>
                      <div className="criteria-item__right">
                        {item.points !== undefined && item.points !== null && (
                          <span className="criteria-item__pts">
                            +{item.points}
                            {item.max_points !== undefined && item.max_points !== null
                              ? `/${item.max_points}`
                              : ''}{' '}
                            pts
                          </span>
                        )}
                        <StatusBadge status={item.status || 'Found'} />
                      </div>
                    </div>
                    {item.reason && <p className="criteria-item__reason">{item.reason}</p>}
                    {item.evidence_ref && (
                      <span className="criteria-item__ref">
                        Evidence Key: <code>{item.evidence_ref}</code>
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="criteria-empty">No contributing criteria recorded for this run.</p>
            )}
          </div>

          <div className="fit-score__criteria-col">
            <h3 className="fit-score__col-heading">
              <IconInfo size={13} />
              <span>Excluded Criteria ({excluded.length})</span>
            </h3>
            {excluded.length > 0 ? (
              <ul className="criteria-list">
                {excluded.map((item, idx) => (
                  <li key={item.criterion || idx} className="criteria-item criteria-item--excluded">
                    <div className="criteria-item__top">
                      <span className="criteria-item__label">{item.label || item.criterion}</span>
                      <StatusBadge status={item.status || 'Not observed'} />
                    </div>
                    {item.reason && <p className="criteria-item__reason">{item.reason}</p>}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="criteria-empty">No criteria were excluded due to missing or blocked evidence.</p>
            )}
          </div>
        </div>
      </div>
    </SectionCard>
  );
}
