// TEMPORARY MOCK DATA FIXTURES
// These are only for frontend testing, UI status verification, and DEV5 Day 4 acceptance checks.
// They strictly match the DEV3 StoreExtractionResult structure:
// - Root: base_url, records_analyzed
// - platform: name, status, confidence, indicators
// - store: name, about
// - contact_social: email, phone, social_links
// - products: title, url, price, currency, description, availability, original_price, discount_price
// - evidence_records: field, value, status, source_url, observed_at, method, confidence

// Fixture 1: Standard successfully extracted store
export const mockStoreProfile = {
  isMock: true,
  mockNotice: "This is temporary sample data for frontend development, not actual store research.",
  status: "succeeded",
  base_url: "https://example.com",
  records_analyzed: 18,
  store: {
    name: "Sample Fashion Store",
    about: "A contemporary apparel and accessories storefront offering sustainable casual wear and everyday essentials.",
  },
  platform: {
    name: "Shopify",
    status: "Found",
    confidence: 0.98,
    indicators: ["Shopify.theme", "cdn.shopify.com", "window.ShopifyAnalytics"],
  },
  contact_social: {
    email: "support@example.com",
    phone: "+1-800-555-0199",
    social_links: [
      "https://instagram.com/samplefashion",
      "https://twitter.com/samplefashion",
    ],
  },
  products: [
    {
      title: "Classic Cotton Crewneck T-Shirt",
      url: "https://example.com/products/classic-cotton-tshirt",
      price: 899,
      currency: "INR",
      description: "100% combed organic cotton crewneck t-shirt.",
      availability: "InStock",
      original_price: 1199,
      discount_price: 899,
    },
    {
      title: "Slim Fit Indigo Denim Jeans",
      url: "https://example.com/products/slim-fit-denim",
      price: 2499,
      currency: "INR",
      description: "Stretch denim jeans with reinforced stitching.",
      availability: "InStock",
      original_price: 2999,
      discount_price: 2499,
    },
    {
      title: "Leather Everyday Crossbody Bag",
      url: "https://example.com/products/crossbody-bag",
      price: 3200,
      currency: "INR",
      description: "Full-grain leather with adjustable shoulder strap.",
      availability: "OutOfStock",
      original_price: 3200,
      discount_price: null,
    },
  ],
  evidence_records: [
    {
      field: "platform",
      value: "Shopify",
      status: "Found",
      method: "DOM",
      confidence: 0.98,
      source_url: "https://example.com",
      observed_at: "2026-11-24T10:15:00Z",
    },
    {
      field: "product.price",
      value: "899.00",
      status: "Found",
      method: "JSON_LD",
      confidence: 1.0,
      source_url: "https://example.com/products/classic-cotton-tshirt",
      observed_at: "2026-11-24T10:15:30Z",
    },
    {
      field: "contact.email",
      value: "support@example.com",
      status: "Found",
      method: "DOM",
      confidence: 0.95,
      source_url: "https://example.com/pages/contact",
      observed_at: "2026-11-24T10:16:00Z",
    },
    {
      field: "contact.phone",
      value: "+1-800-555-0199",
      status: "Found",
      method: "DOM",
      confidence: 0.9,
      source_url: "https://example.com/pages/contact",
      observed_at: "2026-11-24T10:16:00Z",
    },
  ],
};

// Fixture 2: Blocked store fixture (testing anti-bot / access restrictions)
export const mockBlockedStoreProfile = {
  isMock: true,
  mockNotice: "This is temporary sample data for frontend development, not actual store research.",
  status: "blocked",
  base_url: "https://luxury-protected.example.com",
  records_analyzed: 0,
  store: {
    name: "Protected Luxury Store",
    about: null,
  },
  platform: {
    name: null,
    status: "Blocked",
    confidence: null,
    indicators: [],
  },
  contact_social: {
    email: null,
    phone: null,
    social_links: [],
  },
  products: [],
  evidence_records: [
    {
      field: "crawl.status",
      value: "HTTP 403 Forbidden - Access Blocked",
      status: "Blocked",
      method: "HTTP_STATUS",
      confidence: 1.0,
      source_url: "https://luxury-protected.example.com",
      observed_at: "2026-11-24T11:00:00Z",
    },
  ],
};

// Fixture 3: Uncertain & partial data fixture (testing unverified / not observed states)
export const mockUncertainStoreProfile = {
  isMock: true,
  mockNotice: "This is temporary sample data for frontend development, not actual store research.",
  status: "succeeded",
  base_url: "https://niche-store.example.com",
  records_analyzed: 4,
  store: {
    name: "Custom Niche Brand",
    about: null,
  },
  platform: {
    name: "Custom Cart",
    status: "Unverified",
    confidence: 0.45,
    indicators: ["custom-cart.js"],
  },
  contact_social: {
    email: null,
    phone: null,
    social_links: ["https://instagram.com/nichestore"],
  },
  products: [],
  evidence_records: [
    {
      field: "platform",
      value: "Custom Cart",
      status: "Unverified",
      method: "SCRIPT_REGEX",
      confidence: 0.45,
      source_url: "https://niche-store.example.com",
      observed_at: "2026-11-24T11:10:00Z",
    },
    {
      field: "contact.email",
      value: null,
      status: "Not observed",
      method: "DOM",
      confidence: 0.8,
      source_url: "https://niche-store.example.com",
      observed_at: "2026-11-24T11:10:00Z",
    },
    {
      field: "contact.phone",
      value: null,
      status: "Unavailable",
      method: "DOM",
      confidence: 0.0,
      source_url: "https://niche-store.example.com",
      observed_at: "2026-11-24T11:10:00Z",
    },
  ],
};
