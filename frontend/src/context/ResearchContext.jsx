import { useCallback, useState } from 'react';
import useTheme from '../hooks/useTheme.js';
import {
  mockStoreProfile,
  mockBlockedStoreProfile,
  mockUncertainStoreProfile,
} from '../services/mockApi.js';
import { apiRequest } from '../services/api.js';
import { isApiConfigured } from '../config/index.js';
import { validateSearchInput } from '../utils/urlValidation.js';
import { ResearchContext } from './researchContextInstance.js';

export function ResearchProvider({ children }) {
  const { theme, toggleTheme } = useTheme();
  const [storeInput, setStoreInput] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [researchStatus, setResearchStatus] = useState('idle');
  const [result, setResult] = useState(null);

  const handleSearch = useCallback(
    async (e, query, validationOverride) => {
      if (e && e.preventDefault) e.preventDefault();

      const rawTarget = (query !== undefined ? query : storeInput).trim();
      const validation = validationOverride || validateSearchInput(rawTarget);

      // Reject empty, incomplete ("h", "www"), or malformed inputs
      if (!validation.isValid) {
        setError(validation.error);
        setResult(null);
        setResearchStatus('idle');
        return;
      }

      setError('');
      setResult(null);
      setLoading(true);
      setResearchStatus('validating');

      // Distinction between store_name input and url input
      if (validation.type === 'store_name') {
        const storeName = validation.storeName || validation.value;
        try {
          await new Promise((res) => setTimeout(res, 350));
          setResearchStatus('processing');
          await new Promise((res) => setTimeout(res, 350));

          // Store-name submission:
          // Do NOT convert store name to a URL, and do NOT invent synthetic URLs!
          // base_url is explicitly null.
          // Clearly label store-name submissions as mock / unsupported pending backend discovery API.
          setResult({
            isMock: true,
            queryType: 'store_name',
            status: 'unsupported',
            base_url: null,
            store: {
              name: storeName,
              about: null,
            },
            platform: {
              name: 'Not observed',
              status: 'unsupported',
              confidence: null,
              indicators: [],
            },
            products: [],
            contact_social: {
              email: null,
              phone: null,
              social_links: [],
            },
            evidence_records: [],
            records_analyzed: 0,
            mockNotice: `Store-name query for "${storeName}". Official website discovery API is pending backend integration. No website URL was invented.`,
            message: `Store-name query for "${storeName}". Official website resolution pending backend discovery API integration.`,
          });
          setResearchStatus('succeeded');
        } catch {
          setError('Something went wrong during research. Please try again.');
          setResearchStatus('failed');
        } finally {
          setLoading(false);
        }
        return;
      }

      // URL research flow
      const target = validation.normalizedUrl;

      try {
        // Stage 1: Validating
        await new Promise((res) => setTimeout(res, 400));
        setResearchStatus('crawling');

        // Stage 2: Crawling & Extraction
        await new Promise((res) => setTimeout(res, 600));
        setResearchStatus('processing');

        // If backend API URL is configured, call the live API;
        // otherwise, use clearly labelled temporary mock data for UI testing.
        if (isApiConfigured) {
          try {
            const liveData = await apiRequest('/api/v1/research', {
              method: 'POST',
              body: JSON.stringify({ target }),
            });
            setResult({
              ...liveData,
              queryType: 'url',
            });
            setResearchStatus('succeeded');
          } catch (apiErr) {
            // Graceful fallback to mock preview with clear notification
            setResearchStatus('succeeded');
            setResult({
              ...mockStoreProfile,
              queryType: 'url',
              base_url: target.startsWith('http') ? target : `https://${target}`,
              store: {
                ...mockStoreProfile.store,
                name: target.replace(/^https?:\/\//i, '').split('/')[0],
              },
              message: `API note: Live backend returned (${apiErr.message}). Displaying mock preview.`,
            });
          }
        } else {
          // TEMPORARY: Isolated mock data fixtures for UI testing and status verification
          await new Promise((res) => setTimeout(res, 500));
          let sample = mockStoreProfile;
          if (/block|protected/i.test(target)) {
            sample = mockBlockedStoreProfile;
          } else if (/uncertain|niche|sparse/i.test(target)) {
            sample = mockUncertainStoreProfile;
          }

          setResult({
            ...sample,
            queryType: 'url',
            base_url: target.startsWith('http') ? target : `https://${target}`,
            store: {
              ...sample.store,
              name: sample.store?.name || target.replace(/^https?:\/\//i, '').split('/')[0],
            },
          });
          setResearchStatus(sample.status);
        }
      } catch {
        setError('Something went wrong during research. Please try again.');
        setResearchStatus('failed');
      } finally {
        setLoading(false);
      }
    },
    [storeInput],
  );

  const handleReset = useCallback(() => {
    setStoreInput('');
    setError('');
    setResult(null);
    setResearchStatus('idle');
  }, []);

  const handleDownloadJson = useCallback(() => {
    if (!result) return;
    const dataStr =
      'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(result, null, 2));
    const downloadAnchor = document.createElement('a');
    const storeIdentifier = result.store?.name || result.base_url || 'store';
    const filename = `${storeIdentifier.toLowerCase().replace(/[^a-z0-9]/g, '_')}_profile.json`;
    downloadAnchor.setAttribute('href', dataStr);
    downloadAnchor.setAttribute('download', filename);
    document.body.appendChild(downloadAnchor);
    downloadAnchor.click();
    downloadAnchor.remove();
  }, [result]);

  const value = {
    theme,
    toggleTheme,
    storeInput,
    setStoreInput,
    error,
    setError,
    loading,
    setLoading,
    researchStatus,
    setResearchStatus,
    result,
    setResult,
    handleSearch,
    handleReset,
    handleDownloadJson,
  };

  return <ResearchContext.Provider value={value}>{children}</ResearchContext.Provider>;
}
