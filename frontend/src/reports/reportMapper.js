/**
 * Canonical single-store report view-model builder for Day 13 XLSX & PDF templates.
 * Preserves missing, uncertain, and blocked statuses verbatim. Never invents values or scores.
 */

function formatUtcTimestamp(ts) {
  if (!ts) return 'Not observed';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return String(ts);
  return d.toISOString().replace('T', ' ').substring(0, 19) + ' UTC';
}

function formatConfidenceDisplay(conf) {
  if (conf === undefined || conf === null || conf === '') return 'Not observed';
  if (typeof conf === 'number') {
    const pct = conf >= 0 && conf <= 1 ? Math.round(conf * 100) : Math.round(conf);
    return `${pct}%`;
  }
  return String(conf);
}

function formatOptionalValue(val) {
  if (val === undefined || val === null || val === '') return 'Not observed';
  return String(val);
}

export function buildReportModel(profile, generatedAt = new Date().toISOString()) {
  const safeProfile = profile || {};
  const isBlocked =
    safeProfile.status === 'blocked' ||
    safeProfile.status === 'Blocked' ||
    safeProfile.platform?.status === 'Blocked';
  const defaultSignalStatus = isBlocked ? 'Blocked' : 'Not observed';

  const storeName = safeProfile.store?.name || 'Not observed';
  const websiteUrl = safeProfile.base_url || 'Not observed';
  const overallStatus = safeProfile.status || safeProfile.platform?.status || 'Not observed';

  const scanScope = {
    pagesScannedCount:
      safeProfile.scan_scope?.pages_scanned_count ?? 'Not observed',
    maxPages: safeProfile.scan_scope?.max_pages ?? 'Not observed',
    observationWindow:
      safeProfile.scan_scope?.observation_window || 'Not observed',
    scopeNote:
      safeProfile.scan_scope?.scope_note ||
      'Based on scanned public pages within bounded crawl limits.',
    pages: Array.isArray(safeProfile.scan_scope?.pages)
      ? safeProfile.scan_scope.pages.map((p) => ({
          url: p.url || '—',
          pageType: p.page_type || 'page',
          status: p.status || 'Not observed',
          observedAt: formatUtcTimestamp(p.observed_at),
        }))
      : [],
  };

  const storeProfile = {
    about: safeProfile.store?.about || 'Not observed',
    category: safeProfile.store?.category?.value || 'Not observed',
    categoryStatus: safeProfile.store?.category?.status || 'Not observed',
    country: safeProfile.store?.country?.value || 'Not observed',
    countryStatus: safeProfile.store?.country?.status || 'Not observed',
    recordsAnalyzed:
      safeProfile.records_analyzed !== undefined && safeProfile.records_analyzed !== null
        ? safeProfile.records_analyzed
        : 'Not observed',
  };

  const products = Array.isArray(safeProfile.products)
    ? safeProfile.products.map((item) => ({
        title: item.title || '—',
        url: item.url || '—',
        price: item.price !== undefined && item.price !== null ? item.price : '—',
        originalPrice:
          item.original_price !== undefined && item.original_price !== null
            ? item.original_price
            : '—',
        discountPrice:
          item.discount_price !== undefined && item.discount_price !== null
            ? item.discount_price
            : '—',
        currency: item.currency || '—',
        availability: item.availability || 'Not observed',
        description: item.description || '—',
      }))
    : [];

  // Technology & Marketing observations across all 6 Day 10 categories
  const techObservations = [];
  const platform = safeProfile.platform || {};
  techObservations.push({
    category: 'E-Commerce Platform',
    name: platform.name || defaultSignalStatus,
    status: platform.status || (platform.name ? 'Found' : defaultSignalStatus),
    confidence: formatConfidenceDisplay(platform.confidence),
    qualification:
      platform.qualification ||
      (platform.status === 'Unverified'
        ? 'Possible detection — not confirmed installation.'
        : 'Based on scanned public pages.'),
    evidence: Array.isArray(platform.indicators) && platform.indicators.length > 0
      ? platform.indicators.join(', ')
      : 'Not observed',
    sourceUrl: platform.source_url || websiteUrl,
  });

  const marketingTools = Array.isArray(safeProfile.marketing_tools)
    ? safeProfile.marketing_tools
    : [];
  if (marketingTools.length > 0) {
    marketingTools.forEach((t) => {
      techObservations.push({
        category: t.category || 'Marketing Tool',
        name: t.name || 'Marketing Tool',
        status: t.status || defaultSignalStatus,
        confidence: formatConfidenceDisplay(t.confidence),
        qualification: t.qualification || 'Based on scanned public pages.',
        evidence: Array.isArray(t.indicators) && t.indicators.length > 0 ? t.indicators.join(', ') : 'Not observed',
        sourceUrl: t.source_url || websiteUrl,
      });
    });
  } else {
    techObservations.push({
      category: 'Marketing Tools',
      name: 'Email & CRM Tools',
      status: defaultSignalStatus,
      confidence: 'Not observed',
      qualification: 'Not observed in scanned public pages — does not prove not installed.',
      evidence: 'Not observed',
      sourceUrl: websiteUrl,
    });
  }

  const reviewApps = Array.isArray(safeProfile.review_apps)
    ? safeProfile.review_apps
    : [];
  if (reviewApps.length > 0) {
    reviewApps.forEach((r) => {
      techObservations.push({
        category: 'Review Application',
        name: r.name || 'Review App',
        status: r.status || defaultSignalStatus,
        confidence: formatConfidenceDisplay(r.confidence),
        qualification: r.qualification || 'Based on scanned public pages.',
        evidence: Array.isArray(r.indicators) && r.indicators.length > 0 ? r.indicators.join(', ') : 'Not observed',
        sourceUrl: r.source_url || websiteUrl,
      });
    });
  } else {
    techObservations.push({
      category: 'Review Application',
      name: 'Review Apps',
      status: defaultSignalStatus,
      confidence: 'Not observed',
      qualification: 'Not observed in scanned public pages — does not prove not installed.',
      evidence: 'Not observed',
      sourceUrl: websiteUrl,
    });
  }

  const sig = safeProfile.marketing_signals || {};
  techObservations.push({
    category: 'Signup Forms',
    name: 'Email / Lead Capture Forms',
    status: sig.signup_forms?.status || defaultSignalStatus,
    confidence: formatConfidenceDisplay(sig.signup_forms?.confidence),
    qualification: sig.signup_forms?.qualification || 'Based on scanned public pages.',
    evidence:
      Array.isArray(sig.signup_forms?.observed_types) && sig.signup_forms.observed_types.length > 0
        ? sig.signup_forms.observed_types.join('; ')
        : sig.signup_forms?.evidence || 'Not observed',
    sourceUrl: sig.signup_forms?.source_url || websiteUrl,
  });

  techObservations.push({
    category: 'Discount & Offer Signals',
    name: 'Promotions & Price Discounts',
    status: sig.discount_offers?.status || defaultSignalStatus,
    confidence: formatConfidenceDisplay(sig.discount_offers?.confidence),
    qualification: sig.discount_offers?.qualification || 'Based on scanned public pages.',
    evidence:
      Array.isArray(sig.discount_offers?.observed_offers) &&
      sig.discount_offers.observed_offers.length > 0
        ? sig.discount_offers.observed_offers.join('; ')
        : sig.discount_offers?.evidence || 'Not observed',
    sourceUrl: sig.discount_offers?.source_url || websiteUrl,
  });

  techObservations.push({
    category: 'SMS Marketing',
    name: 'SMS Providers & Opt-In',
    status: sig.sms_marketing?.status || defaultSignalStatus,
    confidence: formatConfidenceDisplay(sig.sms_marketing?.confidence),
    qualification:
      sig.sms_marketing?.qualification ||
      'Not observed in scanned public pages — does not prove not installed.',
    evidence:
      Array.isArray(sig.sms_marketing?.providers) && sig.sms_marketing.providers.length > 0
        ? sig.sms_marketing.providers.join(', ')
        : sig.sms_marketing?.evidence || 'Not observed',
    sourceUrl: sig.sms_marketing?.source_url || websiteUrl,
  });

  const contacts = {
    email: safeProfile.contact_social?.email || 'Not observed',
    phone: safeProfile.contact_social?.phone || 'Not observed',
    socialLinks: Array.isArray(safeProfile.contact_social?.social_links)
      ? safeProfile.contact_social.social_links
      : [],
  };

  const fitScore = safeProfile.fit_score
    ? {
        score:
          typeof safeProfile.fit_score.score === 'number'
            ? safeProfile.fit_score.score
            : 'Insufficient Data',
        maxScore: safeProfile.fit_score.max_score ?? 100,
        rating: safeProfile.fit_score.rating || 'Not observed',
        version: safeProfile.fit_score.version || 'Not specified',
        sufficientData: safeProfile.fit_score.sufficient_data !== false,
        insufficientReason: safeProfile.fit_score.insufficient_reason || null,
        coveragePct:
          typeof safeProfile.fit_score.coverage?.percentage === 'number'
            ? `${safeProfile.fit_score.coverage.percentage}%`
            : 'Not observed',
        contributing: Array.isArray(safeProfile.fit_score.contributing_criteria)
          ? safeProfile.fit_score.contributing_criteria
          : [],
        excluded: Array.isArray(safeProfile.fit_score.excluded_criteria)
          ? safeProfile.fit_score.excluded_criteria
          : [],
      }
    : null;

  const narrative = safeProfile.narrative
    ? {
        status: safeProfile.narrative.status || 'Not observed',
        modeLabel: safeProfile.narrative.is_fallback ? 'Deterministic Fallback' : 'AI Narrative',
        modelUsed: safeProfile.narrative.model_used || 'Not specified',
        scopeNote:
          safeProfile.narrative.scope_note ||
          'Based on scanned public pages only.',
        summary: safeProfile.narrative.summary || 'Not observed',
        marketingGaps: Array.isArray(safeProfile.narrative.marketing_gaps)
          ? safeProfile.narrative.marketing_gaps
          : [],
        limitations: Array.isArray(safeProfile.narrative.limitations)
          ? safeProfile.narrative.limitations
          : [],
      }
    : null;

  const evidenceRecords = Array.isArray(safeProfile.evidence_records)
    ? safeProfile.evidence_records.map((ev) => ({
        field: ev.field || '—',
        value: formatOptionalValue(ev.value),
        status: ev.status || 'Not observed',
        method: ev.method || '—',
        confidence: formatConfidenceDisplay(ev.confidence),
        observedAt: formatUtcTimestamp(ev.observed_at),
        sourceUrl: ev.source_url || '—',
      }))
    : [];

  const limitations = [
    ...(narrative?.limitations || []),
    ...(isBlocked
      ? ['Target website blocked automated inspection; protected pages were not bypassed.']
      : []),
    'All findings are strictly limited to publicly accessible pages scanned during the bounded crawl window.',
    '"Not observed" does not prove that a feature or tool is not installed.',
  ];

  return {
    generatedAt: formatUtcTimestamp(generatedAt),
    isMock: Boolean(safeProfile.isMock),
    storeName,
    websiteUrl,
    overallStatus,
    scanScope,
    storeProfile,
    products,
    techObservations,
    contacts,
    fitScore,
    narrative,
    evidenceRecords,
    limitations: Array.from(new Set(limitations)),
  };
}
