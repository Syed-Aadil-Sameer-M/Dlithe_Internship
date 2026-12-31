import { describe, expect, it } from 'vitest';
import { mapApiProfile } from './profileMapper.js';

describe('mapApiProfile', () => {
  it('maps the API profile contract to the existing profile views', () => {
    const profile = mapApiProfile({
      input_url: 'https://example.com/',
      name: 'Example Store',
      platform: 'shopify',
      platform_confidence: 'high',
      source_pages: ['https://example.com/', 'https://example.com/about'],
      contact_email: 'hello@example.com',
      contact_phone: null,
      evidence: [
        {
          field_key: 'platform',
          value: 'shopify',
          status: 'found',
          source_url: 'https://example.com/',
        },
      ],
      detected_technologies: [
        { category: 'ecommerce', name: 'Shopify' },
        { category: 'marketing', name: 'Klaviyo' },
      ],
      social_links: [{ url: 'https://instagram.com/example' }],
      fit_score: null,
    });

    expect(profile.store.name).toBe('Example Store');
    expect(profile.base_url).toBe('https://example.com/');
    expect(profile.records_analyzed).toBe(2);
    expect(profile.platform).toEqual({
      name: 'Shopify',
      status: 'found',
      confidence: 'high',
      indicators: ['Shopify'],
    });
    expect(profile.contact_social.email).toBe('hello@example.com');
    expect(profile.contact_social.social_links).toEqual([
      'https://instagram.com/example',
    ]);
    expect(profile.evidence_records[0].field).toBe('platform');
  });

  it('preserves unknown platform and missing evidence instead of guessing', () => {
    const profile = mapApiProfile({
      input_url: 'https://example.com/',
      platform: 'unknown',
      platform_confidence: 'low',
      evidence: [],
    });

    expect(profile.platform.name).toBeNull();
    expect(profile.platform.status).toBe('not_observed');
    expect(profile.products).toEqual([]);
  });
});
