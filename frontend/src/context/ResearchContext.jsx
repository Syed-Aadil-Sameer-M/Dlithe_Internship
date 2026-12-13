import { useCallback, useEffect, useRef, useState } from 'react';
import useTheme from '../hooks/useTheme.js';
import {
  mockStoreProfile,
  mockWooCommerceProfile,
  mockMagentoProfile,
  mockBlockedStoreProfile,
  mockUncertainStoreProfile,
  REFERENCE_STORE_FIXTURES,
} from '../services/mockApi.js';
import {
  submitResearch,
  fetchJobStatus,
  TERMINAL_JOB_STATUSES,
} from '../services/api.js';
import { isApiConfigured } from '../config/index.js';
import { validateSearchInput } from '../utils/urlValidation.js';
import { ResearchContext } from './researchContextInstance.js';
import {
  POLL_INTERVAL_MS,
  MAX_POLL_ATTEMPTS,
  normalizeJobStatus,
  extractPayloadFromResponse,
} from './researchJobUtils.js';

export function ResearchProvider({ children }) {
  const { theme, toggleTheme } = useTheme();
  const [storeInput, setStoreInput] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [researchStatus, setResearchStatus] = useState('idle');
  const [result, setResult] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [jobInfo, setJobInfo] = useState(null);
  const [lastSubmitted, setLastSubmitted] = useState(null);

  const pollTimerRef = useRef(null);
  const abortControllerRef = useRef(null);
  const activeRunIdRef = useRef(0);

  const cancelOngoingWork = useCallback(() => {
    activeRunIdRef.current += 1;
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      cancelOngoingWork();
    };
  }, [cancelOngoingWork]);

  const sleepWithCancellation = (ms, runId) =>
    new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (activeRunIdRef.current !== runId) {
          reject(new Error('CANCELLED'));
        } else {
          resolve();
        }
      }, ms);
      pollTimerRef.current = timer;
    });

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

      cancelOngoingWork();
      const runId = activeRunIdRef.current;
      const controller = new AbortController();
      abortControllerRef.current = controller;

      setError('');
      setResult(null);
      setJobId(null);
      setJobInfo(null);
      setLastSubmitted({ raw: rawTarget, validation });
      setLoading(true);
      setResearchStatus('validating');

      // OFFLINE / MOCK MODE: Plain store-name discovery pending notice
      if (!isApiConfigured && validation.type === 'store_name') {
        const storeName = validation.storeName || validation.value;
        try {
          await sleepWithCancellation(300, runId);
          setResearchStatus('processing');
          await sleepWithCancellation(300, runId);

          if (activeRunIdRef.current !== runId) return;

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
        } catch (err) {
          if (err?.message === 'CANCELLED') return;
          setError('Something went wrong during research. Please try again.');
          setResearchStatus('failed');
        } finally {
          if (activeRunIdRef.current === runId) {
            setLoading(false);
          }
        }
        return;
      }

      const target = validation.type === 'url' ? validation.normalizedUrl : validation.value;

      // LIVE BACKEND API WORKFLOW (when VITE_API_BASE_URL is configured)
      if (isApiConfigured) {
        try {
          setResearchStatus('queued');
          const submitResponse = await submitResearch(target, { signal: controller.signal });

          if (activeRunIdRef.current !== runId) return;

          const returnedJobId = submitResponse?.job_id || submitResponse?.id || null;
          if (returnedJobId) {
            setJobId(returnedJobId);
          }

          const initialStatus = normalizeJobStatus(submitResponse?.status);
          setJobInfo({
            job_id: returnedJobId,
            status: initialStatus,
            stage: submitResponse?.stage || initialStatus,
            progress: typeof submitResponse?.progress === 'number' ? submitResponse.progress : null,
            created_at: submitResponse?.created_at || null,
            updated_at: submitResponse?.updated_at || null,
            error: submitResponse?.error || null,
          });
          setResearchStatus(initialStatus);

          // Handle immediate terminal response (sync or immediate failure/block)
          const immediatePayload = extractPayloadFromResponse(submitResponse);
          if (TERMINAL_JOB_STATUSES.has(initialStatus) && (immediatePayload || initialStatus !== 'succeeded')) {
            if (immediatePayload) {
              setResult({
                ...immediatePayload,
                queryType: validation.type,
              });
            }
            if (initialStatus === 'failed' || initialStatus === 'unavailable' || initialStatus === 'blocked') {
              const msg = submitResponse?.error?.message || submitResponse?.message || submitResponse?.detail;
              if (msg) setError(msg);
            }
            setLoading(false);
            return;
          }

          if (!returnedJobId) {
            throw new Error('Backend did not return a job_id or extraction result.');
          }

          // Bounded polling loop against GET /api/v1/jobs/{job_id}
          let attempts = 0;
          while (attempts < MAX_POLL_ATTEMPTS) {
            attempts += 1;
            await sleepWithCancellation(POLL_INTERVAL_MS, runId);

            if (activeRunIdRef.current !== runId) return;

            const jobData = await fetchJobStatus(returnedJobId, { signal: controller.signal });
            if (activeRunIdRef.current !== runId) return;

            const nextStatus = normalizeJobStatus(jobData?.status);
            setJobInfo({
              job_id: jobData?.job_id || returnedJobId,
              status: nextStatus,
              stage: jobData?.stage || nextStatus,
              progress: typeof jobData?.progress === 'number' ? jobData.progress : null,
              created_at: jobData?.created_at || null,
              updated_at: jobData?.updated_at || null,
              error: jobData?.error || null,
            });
            setResearchStatus(nextStatus);

            if (TERMINAL_JOB_STATUSES.has(nextStatus)) {
              const payload = extractPayloadFromResponse(jobData);
              if (payload) {
                setResult({
                  ...payload,
                  queryType: validation.type,
                });
              }

              if (nextStatus === 'failed' || nextStatus === 'unavailable' || nextStatus === 'blocked') {
                const errMsg =
                  jobData?.error?.message ||
                  jobData?.error ||
                  jobData?.message ||
                  (nextStatus === 'blocked'
                    ? 'Target store blocked automated access.'
                    : nextStatus === 'unavailable'
                      ? 'The research service or target website is currently unavailable.'
                      : 'The research job failed. Please retry.');
                if (typeof errMsg === 'string') {
                  setError(errMsg);
                }
              }
              setLoading(false);
              return;
            }
          }

          // Bounded poll limit exceeded
          setResearchStatus('unavailable');
          setError(
            `Polling timed out after ${Math.round((MAX_POLL_ATTEMPTS * POLL_INTERVAL_MS) / 1000)}s while tracking job ${returnedJobId}. Check backend job status or retry.`
          );
        } catch (apiErr) {
          if (apiErr?.message === 'CANCELLED' || activeRunIdRef.current !== runId) return;

          if (apiErr?.status === 503 || apiErr?.status === 502) {
            setResearchStatus('unavailable');
          } else if (apiErr?.status === 403 || apiErr?.status === 451) {
            setResearchStatus('blocked');
          } else {
            setResearchStatus('failed');
          }

          const detailMsg = apiErr?.detail ? `${apiErr.message} (${apiErr.detail})` : apiErr?.message;
          setError(detailMsg || 'Unable to complete live research request. Please verify the API connection and try again.');
        } finally {
          if (activeRunIdRef.current === runId) {
            setLoading(false);
          }
        }
        return;
      }

      // OFFLINE MOCK MODE (only when VITE_API_BASE_URL is not configured)
      try {
        const mockJobId = `mock-job-${Date.now().toString(36)}`;
        setJobId(mockJobId);
        setJobInfo({
          job_id: mockJobId,
          status: 'queued',
          stage: 'queued',
          progress: null,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          error: null,
        });

        await sleepWithCancellation(250, runId);
        setResearchStatus('queued');

        await sleepWithCancellation(300, runId);
        setResearchStatus('crawling');
        setJobInfo((prev) => (prev ? { ...prev, status: 'crawling', stage: 'crawling' } : prev));

        await sleepWithCancellation(400, runId);
        setResearchStatus('processing');
        setJobInfo((prev) => (prev ? { ...prev, status: 'processing', stage: 'processing' } : prev));

        await sleepWithCancellation(350, runId);
        if (activeRunIdRef.current !== runId) return;

        let sample = mockStoreProfile;
        if (/block|protected/i.test(target)) {
          sample = mockBlockedStoreProfile;
        } else if (/woo|woocommerce/i.test(target)) {
          sample = mockWooCommerceProfile;
        } else if (/magento/i.test(target)) {
          sample = mockMagentoProfile;
        } else if (/uncertain|niche|sparse/i.test(target)) {
          sample = mockUncertainStoreProfile;
        }

        const terminalStatus = normalizeJobStatus(sample.status);
        setResult({
          ...sample,
          queryType: validation.type,
          base_url: target.startsWith('http') ? target : `https://${target}`,
          store: {
            ...sample.store,
            name: sample.store?.name || target.replace(/^https?:\/\//i, '').split('/')[0],
          },
        });
        setJobInfo((prev) => (prev ? { ...prev, status: terminalStatus, stage: terminalStatus } : prev));
        setResearchStatus(terminalStatus);
      } catch (err) {
        if (err?.message === 'CANCELLED' || activeRunIdRef.current !== runId) return;
        setError('Something went wrong during research. Please try again.');
        setResearchStatus('failed');
      } finally {
        if (activeRunIdRef.current === runId) {
          setLoading(false);
        }
      }
    },
    [storeInput, cancelOngoingWork],
  );

  const loadReferenceFixture = useCallback(
    (fixtureId) => {
      if (isApiConfigured) return;
      const match = REFERENCE_STORE_FIXTURES.find((entry) => entry.id === fixtureId);
      if (!match) return;

      cancelOngoingWork();
      setError('');
      setLoading(false);
      setStoreInput(match.target);
      const mockJobId = `mock-ref-${match.id}`;
      const status = normalizeJobStatus(match.fixture.status);
      setJobId(mockJobId);
      setJobInfo({
        job_id: mockJobId,
        status,
        stage: status,
        progress: null,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        error: null,
      });
      setResearchStatus(status);
      setResult({
        ...match.fixture,
        queryType: 'url',
      });
    },
    [cancelOngoingWork],
  );

  const retryLastSearch = useCallback(() => {
    if (!lastSubmitted) return;
    handleSearch(null, lastSubmitted.raw, lastSubmitted.validation);
  }, [lastSubmitted, handleSearch]);

  const handleReset = useCallback(() => {
    cancelOngoingWork();
    setStoreInput('');
    setError('');
    setLoading(false);
    setResult(null);
    setJobId(null);
    setJobInfo(null);
    setLastSubmitted(null);
    setResearchStatus('idle');
  }, [cancelOngoingWork]);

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
    jobId,
    jobInfo,
    isApiConfigured,
    handleSearch,
    handleReset,
    retryLastSearch,
    loadReferenceFixture,
    handleDownloadJson,
  };

  return <ResearchContext.Provider value={value}>{children}</ResearchContext.Provider>;
}
