import { describe, it, expect } from 'vitest';
import {
  validateStoreUrl,
  validateSearchInput,
  EMPTY_INPUT_ERROR,
  INVALID_URL_ERROR,
  INVALID_INPUT_ERROR,
} from './urlValidation.js';

describe('Store URL & Domain Validator (urlValidation.js)', () => {
  describe('Empty and whitespace-only rejection', () => {
    it('rejects empty string with empty input error', () => {
      const res = validateStoreUrl('');
      expect(res.isValid).toBe(false);
      expect(res.error).toBe(EMPTY_INPUT_ERROR);
      expect(res.normalizedUrl).toBeNull();
    });

    it('rejects whitespace-only strings with empty input error', () => {
      const res = validateStoreUrl('     ');
      expect(res.isValid).toBe(false);
      expect(res.error).toBe(EMPTY_INPUT_ERROR);
    });

    it('rejects null and non-string inputs safely', () => {
      expect(validateStoreUrl(null).isValid).toBe(false);
      expect(validateStoreUrl(undefined).isValid).toBe(false);
    });
  });

  describe('Incomplete and invalid string rejection', () => {
    it.each([
      ['h'],
      ['hello'],
      ['www'],
      ['www.'],
      ['test'],
      ['random text'],
      ['store name'],
      ['http://'],
      ['https://'],
      ['http://hello'],
      ['https://www'],
      ['example.'],
      ['.com'],
      ['example..com'],
      ['-example.com'],
      ['example-.com'],
      ['example.c'],
      ['ftp://example.com'],
      ['javascript:alert(1)'],
      ['example.com/invalid url with spaces'],
    ])('rejects invalid input "%s"', (input) => {
      const res = validateStoreUrl(input);
      expect(res.isValid).toBe(false);
      expect(res.error).toBe(INVALID_URL_ERROR);
      expect(res.normalizedUrl).toBeNull();
    });
  });

  describe('Valid domain name acceptance and normalization', () => {
    it('accepts standard domain "example.com" and prepends https://', () => {
      const res = validateStoreUrl('example.com');
      expect(res.isValid).toBe(true);
      expect(res.error).toBeNull();
      expect(res.normalizedUrl).toBe('https://example.com');
    });

    it('accepts standard domain "nike.com" and prepends https://', () => {
      const res = validateStoreUrl('nike.com');
      expect(res.isValid).toBe(true);
      expect(res.error).toBeNull();
      expect(res.normalizedUrl).toBe('https://nike.com');
    });

    it('accepts subdomain "store.allbirds.com" and normalizes to https://', () => {
      const res = validateStoreUrl('store.allbirds.com');
      expect(res.isValid).toBe(true);
      expect(res.normalizedUrl).toBe('https://store.allbirds.com');
    });

    it('accepts country-code domains like "shop.co.uk" and "brand.in"', () => {
      expect(validateStoreUrl('shop.co.uk').normalizedUrl).toBe('https://shop.co.uk');
      expect(validateStoreUrl('brand.in').normalizedUrl).toBe('https://brand.in');
    });

    it('accepts new gTLDs like "fashion.store" and "apparel.shop"', () => {
      expect(validateStoreUrl('fashion.store').normalizedUrl).toBe('https://fashion.store');
      expect(validateStoreUrl('apparel.shop').normalizedUrl).toBe('https://apparel.shop');
    });

    it('trims leading and trailing whitespace on valid inputs', () => {
      const res = validateStoreUrl('   allbirds.com   ');
      expect(res.isValid).toBe(true);
      expect(res.normalizedUrl).toBe('https://allbirds.com');
    });
  });

  describe('Valid HTTP and HTTPS URLs acceptance', () => {
    it('preserves existing https:// protocol', () => {
      const res = validateStoreUrl('https://example.com');
      expect(res.isValid).toBe(true);
      expect(res.normalizedUrl).toBe('https://example.com');
    });

    it('preserves existing http:// protocol', () => {
      const res = validateStoreUrl('http://store.example.com');
      expect(res.isValid).toBe(true);
      expect(res.normalizedUrl).toBe('http://store.example.com');
    });

    it('accepts URLs with paths, queries, and ports', () => {
      expect(validateStoreUrl('https://nike.com/products/shoes').isValid).toBe(true);
      expect(validateStoreUrl('https://example.com/shop?cat=sale').isValid).toBe(true);
      expect(validateStoreUrl('https://example.com:8080/products').isValid).toBe(true);
    });
  });
});

describe('Search Input Validator - Both Store Names & URLs (validateSearchInput)', () => {
  describe('Empty and whitespace-only rejection', () => {
    it('rejects empty and whitespace-only strings', () => {
      const emptyRes = validateSearchInput('');
      expect(emptyRes.isValid).toBe(false);
      expect(emptyRes.error).toBe(EMPTY_INPUT_ERROR);
      expect(emptyRes.type).toBeNull();

      const wsRes = validateSearchInput('   ');
      expect(wsRes.isValid).toBe(false);
      expect(wsRes.error).toBe(EMPTY_INPUT_ERROR);
    });

    it('rejects null and undefined safely', () => {
      expect(validateSearchInput(null).isValid).toBe(false);
      expect(validateSearchInput(undefined).isValid).toBe(false);
    });
  });

  describe('Incomplete and malformed URL input rejection', () => {
    it.each([
      ['h', INVALID_INPUT_ERROR],
      ['www', INVALID_URL_ERROR],
      ['www.', INVALID_URL_ERROR],
      ['http://', INVALID_URL_ERROR],
      ['https://', INVALID_URL_ERROR],
      ['http://hello', INVALID_URL_ERROR],
      ['ftp://example.com', INVALID_URL_ERROR],
      ['example..com', INVALID_URL_ERROR],
      ['.com', INVALID_URL_ERROR],
      ['example.', INVALID_URL_ERROR],
    ])('rejects "%s" with appropriate error', (input, expectedError) => {
      const res = validateSearchInput(input);
      expect(res.isValid).toBe(false);
      expect(res.error).toBe(expectedError);
      expect(res.value).toBeNull();
      expect(res.normalizedUrl).toBeNull();
    });
  });

  describe('Valid plain store name acceptance (NO URL invention)', () => {
    it.each([
      ['Nike'],
      ['Amazon'],
      ['Flipkart'],
      ['Myntra'],
      ['H&M'],
      ["Levi's"],
      ['Urban Outfitters'],
    ])('accepts plain store name "%s" without converting to a URL', (name) => {
      const res = validateSearchInput(name);
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('store_name');
      expect(res.storeName).toBe(name);
      expect(res.value).toBe(name);
      expect(res.normalizedUrl).toBeNull();
      expect(res.error).toBeNull();
    });

    it('trims whitespace around store names while preserving internal casing', () => {
      const res = validateSearchInput('   Nike   ');
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('store_name');
      expect(res.storeName).toBe('Nike');
      expect(res.value).toBe('Nike');
      expect(res.normalizedUrl).toBeNull();
    });
  });

  describe('Valid website URL and domain acceptance', () => {
    it('accepts domain "Nike.com" and normalizes to "https://nike.com"', () => {
      const res = validateSearchInput('Nike.com');
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('url');
      expect(res.normalizedUrl).toBe('https://nike.com');
      expect(res.value).toBe('https://nike.com');
      expect(res.storeName).toBeNull();
    });

    it('accepts domain "example.com" and normalizes to "https://example.com"', () => {
      const res = validateSearchInput('example.com');
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('url');
      expect(res.normalizedUrl).toBe('https://example.com');
      expect(res.storeName).toBeNull();
    });

    it('accepts full URL "https://www.nike.com" and preserves protocol', () => {
      const res = validateSearchInput('https://www.nike.com');
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('url');
      expect(res.normalizedUrl).toBe('https://www.nike.com');
      expect(res.storeName).toBeNull();
    });

    it('accepts URL with path "https://allbirds.com/shoes"', () => {
      const res = validateSearchInput('https://allbirds.com/shoes');
      expect(res.isValid).toBe(true);
      expect(res.type).toBe('url');
      expect(res.normalizedUrl).toBe('https://allbirds.com/shoes');
    });
  });
});
