import { buildReportModel } from './reportMapper.js';

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Generates an escaped, print-ready HTML single-store PDF template document.
 * All scraped/untrusted fields are HTML-escaped prior to interpolation.
 */
export function buildPdfHtmlTemplate(profile, generatedAt = new Date().toISOString()) {
  const m = buildReportModel(profile, generatedAt);

  const productRowsHtml =
    m.products.length > 0
      ? m.products
          .map(
            (p) => `
          <tr>
            <td>${escapeHtml(p.title)}</td>
            <td>${escapeHtml(p.price)}</td>
            <td>${escapeHtml(p.originalPrice)}</td>
            <td>${escapeHtml(p.discountPrice)}</td>
            <td>${escapeHtml(p.currency)}</td>
            <td>${escapeHtml(p.availability)}</td>
          </tr>`
          )
          .join('')
      : '<tr><td colspan="6">No products observed on scanned public pages.</td></tr>';

  const techRowsHtml = m.techObservations
    .map(
      (t) => `
      <tr>
        <td>${escapeHtml(t.category)}</td>
        <td>${escapeHtml(t.name)}</td>
        <td><strong>${escapeHtml(t.status)}</strong></td>
        <td>${escapeHtml(t.confidence)}</td>
        <td>${escapeHtml(t.qualification)}</td>
      </tr>`
    )
    .join('');

  const evidenceRowsHtml =
    m.evidenceRecords.length > 0
      ? m.evidenceRecords
          .map(
            (ev) => `
          <tr>
            <td><code>${escapeHtml(ev.field)}</code></td>
            <td>${escapeHtml(ev.value)}</td>
            <td>${escapeHtml(ev.status)}</td>
            <td>${escapeHtml(ev.method)}</td>
            <td>${escapeHtml(ev.confidence)}</td>
            <td>${escapeHtml(ev.sourceUrl)}</td>
          </tr>`
          )
          .join('')
      : '<tr><td colspan="6">No evidence records attached.</td></tr>';

  const limitationsHtml = m.limitations.map((l) => `<li>${escapeHtml(l)}</li>`).join('');

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>${escapeHtml(m.storeName)} — Store Research Brief</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; color: #262521; margin: 28px; line-height: 1.45; font-size: 12px; }
  h1 { color: #851D3B; margin: 0 0 4px; font-size: 20px; }
  h2 { color: #414B38; border-bottom: 1px solid #E8D8C5; padding-bottom: 4px; margin: 18px 0 8px; font-size: 14px; }
  .meta { color: #48463F; font-size: 11px; margin-bottom: 12px; }
  .banner { background: #FAF6ED; border: 1px solid #E8D8C5; padding: 8px 12px; border-radius: 6px; margin-bottom: 14px; font-size: 11px; }
  table { width: 100%; border-collapse: collapse; margin-top: 6px; font-size: 11px; }
  th, td { border: 1px solid #E8D8C5; padding: 6px 8px; text-align: left; vertical-align: top; }
  th { background: #F5EFE4; font-size: 10px; text-transform: uppercase; }
  code { font-family: ui-monospace, monospace; font-size: 10px; }
  @media print { body { margin: 12mm; } }
</style>
</head>
<body>
  <h1>${escapeHtml(m.storeName)} — Store Research Brief</h1>
  <div class="meta">
    Generated: ${escapeHtml(m.generatedAt)} | URL: ${escapeHtml(m.websiteUrl)} | Status: <strong>${escapeHtml(m.overallStatus)}</strong>
  </div>
  <div class="banner">
    <strong>Scope Note:</strong> ${escapeHtml(m.scanScope.scopeNote)}
    ${m.isMock ? ' | <strong>Mode:</strong> Frontend Mock Prototype Data (Not Live Backend Export)' : ''}
  </div>

  <h2>1. Store Profile &amp; Contacts</h2>
  <p><strong>About:</strong> ${escapeHtml(m.storeProfile.about)}</p>
  <p><strong>Email:</strong> ${escapeHtml(m.contacts.email)} | <strong>Phone:</strong> ${escapeHtml(m.contacts.phone)} | <strong>Records Analyzed:</strong> ${escapeHtml(m.storeProfile.recordsAnalyzed)}</p>

  <h2>2. Products (${m.products.length})</h2>
  <table>
    <thead><tr><th>Title</th><th>Price</th><th>Orig. Price</th><th>Disc. Price</th><th>Currency</th><th>Availability</th></tr></thead>
    <tbody>${productRowsHtml}</tbody>
  </table>

  <h2>3. Technology &amp; Marketing Signals</h2>
  <table>
    <thead><tr><th>Category</th><th>Signal</th><th>Status</th><th>Confidence</th><th>Qualification</th></tr></thead>
    <tbody>${techRowsHtml}</tbody>
  </table>

  <h2>4. Explainable Fit Score &amp; Narrative</h2>
  <p><strong>Fit Score:</strong> ${m.fitScore ? `${escapeHtml(m.fitScore.score)} / ${escapeHtml(m.fitScore.maxScore)} (${escapeHtml(m.fitScore.rating)}, Coverage: ${escapeHtml(m.fitScore.coveragePct)}, Version: ${escapeHtml(m.fitScore.version)})` : 'Pending D4 Backend Score'}</p>
  <p><strong>Narrative (${m.narrative ? escapeHtml(m.narrative.modeLabel) : 'Unavailable'}):</strong> ${m.narrative ? escapeHtml(m.narrative.summary) : 'No backend narrative provided.'}</p>

  <h2>5. Evidence Audit Trail (${m.evidenceRecords.length})</h2>
  <table>
    <thead><tr><th>Field</th><th>Value</th><th>Status</th><th>Method</th><th>Confidence</th><th>Source URL</th></tr></thead>
    <tbody>${evidenceRowsHtml}</tbody>
  </table>

  <h2>6. Limitations &amp; Unknowns</h2>
  <ul>${limitationsHtml}</ul>
</body>
</html>`;
}
