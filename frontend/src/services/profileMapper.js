function displayPlatform(value) {
  if (!value || value === "unknown") return null;
  return value.charAt(0).toUpperCase() + value.slice(1);
}

export function mapApiProfile(profile) {
  const evidenceRecords = Array.isArray(profile.evidence) ? profile.evidence : [];
  const platformEvidence = evidenceRecords.find((record) =>
    ["platform", "technology.ecommerce_platform"].includes(record.field_key)
  );
  const aboutEvidence = evidenceRecords.find(
    (record) => record.field_key === "store.about_text" && record.status === "found"
  );
  const technologies = Array.isArray(profile.detected_technologies)
    ? profile.detected_technologies
    : [];
  const platform = displayPlatform(profile.platform);
  const socialLinks = Array.isArray(profile.social_links)
    ? profile.social_links.map((link) => link.url).filter(Boolean)
    : [];

  return {
    status: "succeeded",
    queryType: "url",
    base_url: profile.input_url,
    storeUrl: profile.input_url,
    storeName: profile.name,
    store: {
      name: profile.name,
      about: aboutEvidence?.value || null,
    },
    records_analyzed: Array.isArray(profile.source_pages)
      ? profile.source_pages.length
      : 0,
    platform: {
      name: platform,
      status: platformEvidence?.status || (platform ? "found" : "not_observed"),
      confidence: profile.platform_confidence,
      indicators: technologies
        .filter((technology) =>
          ["ecommerce", "platform"].includes(technology.category)
        )
        .map((technology) => technology.name),
    },
    contact_social: {
      email: profile.contact_email || null,
      phone: profile.contact_phone || null,
      social_links: socialLinks,
    },
    products: Array.isArray(profile.products) ? profile.products : [],
    evidence_records: evidenceRecords.map((record) => ({
      ...record,
      field: record.field_key,
    })),
    fit_score: profile.fit_score || null,
    marketing_gap_note: profile.marketing_gap_note || null,
  };
}
