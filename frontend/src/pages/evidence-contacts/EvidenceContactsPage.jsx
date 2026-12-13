import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconExternalLink, IconShield } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './EvidenceContactsPage.css';

/**
 * Format timestamp into clean ISO UTC string.
 */
function formatTimestamp(ts) {
  if (!ts) return '—';
  try {
    const d = new Date(ts);
    if (isNaN(d.getTime())) return String(ts);
    return d.toISOString().replace('T', ' ').substring(0, 19) + ' UTC';
  } catch {
    return String(ts);
  }
}

/**
 * Format evidence value into clean display string.
 * Missing or empty values display '—' without assuming factual states.
 */
function formatEvidenceValue(val) {
  if (val === null || val === undefined || val === '') {
    return '—';
  }
  return String(val);
}

/**
 * Format confidence value preserving its semantic meaning.
 * Decimal values (0.0 to 1.0) render as percentages (e.g. 0.98 -> 98%).
 * Whole numbers or strings are displayed clearly.
 */
function formatConfidence(conf) {
  if (conf === undefined || conf === null || conf === '') return '—';
  if (typeof conf === 'number') {
    if (conf >= 0 && conf <= 1) {
      return `${Math.round(conf * 100)}%`;
    }
    return `${Math.round(conf)}%`;
  }
  return String(conf);
}

/**
 * Derives a clean display label for a social link URL.
 */
function getSocialLabel(url) {
  if (!url) return 'Social Link';
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.replace(/^www\./, '');
    if (host.includes('instagram.com')) return 'Instagram';
    if (host.includes('twitter.com') || host.includes('x.com')) return 'Twitter / X';
    if (host.includes('facebook.com')) return 'Facebook';
    if (host.includes('linkedin.com')) return 'LinkedIn';
    if (host.includes('youtube.com')) return 'YouTube';
    if (host.includes('pinterest.com')) return 'Pinterest';
    if (host.includes('tiktok.com')) return 'TikTok';
    return host;
  } catch {
    return 'Social Link';
  }
}

/** Displays contact information and verifiable evidence trail according to DEV3 contract. */
export default function EvidenceContactsPage({
  contactSocial: propContactSocial,
  evidenceRecords: propEvidenceRecords,
  contacts,
  evidence,
}) {
  const navigate = useNavigate();
  const { result } = useResearch();

  const contactData = propContactSocial !== undefined ? propContactSocial : result?.contact_social || {};
  const email = contactData.email || null;
  const phone = contactData.phone || null;
  const socialLinks = Array.isArray(contactData.social_links)
    ? contactData.social_links
    : [];

  // Backward compatibility fallback if legacy contacts array is provided
  const hasLegacyContacts = Array.isArray(contacts) && contacts.length > 0;

  // Normalize evidence records
  const records = propEvidenceRecords !== undefined
    ? propEvidenceRecords
    : Array.isArray(result?.evidence_records)
      ? result.evidence_records
      : Array.isArray(evidence)
        ? evidence
        : [];
  const hasEvidence = records.length > 0;

  if (!result && propContactSocial === undefined && propEvidenceRecords === undefined) {
    return (
      <SectionCard
        id="evidence-contacts"
        title="Evidence & Public Contacts"
        description="Publicly observed contact channels and audit trail of extracted field evidence."
        icon={IconShield}
      >
        <EmptyState
          icon={IconShield}
          title="No evidence records available yet"
          description="Enter a store name or domain on the Dashboard to inspect public contact channels and verifiable evidence audit records."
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
      id="evidence-contacts"
      title="Evidence & Public Contacts"
      description="Publicly observed contact channels and audit trail of extracted field evidence."
      icon={IconShield}
    >
      <div className="evidence-contact-grid">
        {/* Contact info */}
        <div>
          <h3 className="sub-heading">Observed Public Contacts</h3>
          <div className="contacts-subgrid">
            {/* Email Channel */}
            <div className="contact-card">
              <div className="contact-card__info">
                <span className="contact-card__type">Email</span>
                <span className="contact-card__val">
                  {email ? (
                    <a href={`mailto:${email}`} className="contact-card__link">
                      {email}
                    </a>
                  ) : (
                    'Not observed'
                  )}
                </span>
              </div>
              <StatusBadge status={email ? 'Found' : 'Not observed'} />
            </div>

            {/* Phone Channel */}
            <div className="contact-card">
              <div className="contact-card__info">
                <span className="contact-card__type">Phone</span>
                <span className="contact-card__val">
                  {phone ? (
                    <a href={`tel:${phone}`} className="contact-card__link">
                      {phone}
                    </a>
                  ) : (
                    'Not observed'
                  )}
                </span>
              </div>
              <StatusBadge status={phone ? 'Found' : 'Not observed'} />
            </div>

            {/* Social Links Channels */}
            {socialLinks.length > 0 ? (
              socialLinks.map((link, idx) => (
                <div key={link || idx} className="contact-card">
                  <div className="contact-card__info">
                    <span className="contact-card__type">{getSocialLabel(link)}</span>
                    <span className="contact-card__val">
                      <a
                        href={link}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="contact-card__link"
                      >
                        <span>{link}</span>
                        <IconExternalLink size={11} />
                      </a>
                    </span>
                  </div>
                  <StatusBadge status="Found" />
                </div>
              ))
            ) : hasLegacyContacts ? (
              contacts.map((c, i) => (
                <div key={i} className="contact-card">
                  <div className="contact-card__info">
                    <span className="contact-card__type">{c.type || 'Contact'}</span>
                    <span className="contact-card__val">
                      {c.url ? (
                        <a href={c.url} target="_blank" rel="noopener noreferrer" className="contact-card__link">
                          {c.value}
                        </a>
                      ) : (
                        c.value || 'Unavailable'
                      )}
                    </span>
                  </div>
                  <StatusBadge status={c.status} />
                </div>
              ))
            ) : (
              <div className="contact-card">
                <div className="contact-card__info">
                  <span className="contact-card__type">Social Links</span>
                  <span className="contact-card__val">Not observed</span>
                </div>
                <StatusBadge status="Not observed" />
              </div>
            )}
          </div>
        </div>

        {/* Evidence audit log */}
        <div>
          <h3 className="sub-heading">Evidence Audit Trail</h3>
          {hasEvidence ? (
            <div className="evidence-table-container">
              <table className="evidence-table">
                <thead>
                  <tr>
                    <th scope="col">Field Key</th>
                    <th scope="col">Observed Value</th>
                    <th scope="col">Status</th>
                    <th scope="col">Method</th>
                    <th scope="col">Confidence</th>
                    <th scope="col">Observed At</th>
                    <th scope="col">Source URL</th>
                  </tr>
                </thead>
                <tbody>
                  {records.map((ev, i) => (
                    <tr key={ev.field ? `${ev.field}-${i}` : i}>
                      <td className="evidence-table__field">{ev.field || '—'}</td>
                      <td className="evidence-table__value">{formatEvidenceValue(ev.value)}</td>
                      <td>
                        <StatusBadge status={ev.status} />
                      </td>
                      <td>{ev.method || '—'}</td>
                      <td>{formatConfidence(ev.confidence)}</td>
                      <td className="evidence-table__timestamp">
                        {ev.observed_at ? formatTimestamp(ev.observed_at) : '—'}
                      </td>
                      <td className="evidence-table__source">
                        {ev.source_url ? (
                          <a
                            href={ev.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="evidence-table__link"
                          >
                            <span>{ev.source_url}</span>
                            <IconExternalLink size={12} style={{ display: 'inline', marginLeft: 4 }} />
                          </a>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyState
              icon={IconShield}
              title="No evidence records yet"
              description="Traceable observation records linking every extracted field to its source page and timestamp will appear here."
            />
          )}
        </div>
      </div>
    </SectionCard>
  );
}
