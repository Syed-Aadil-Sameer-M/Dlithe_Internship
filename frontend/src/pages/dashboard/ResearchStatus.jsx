import {
  IconAlert,
  IconBolt,
  IconCheck,
  IconClock,
  IconInfo,
  IconRefresh,
  IconSearch,
  IconShield,
} from '../../components/common/Icons.jsx';
import './ResearchStatus.css';

const statusMessages = {
  idle: {
    title: 'Ready to research',
    message: 'Enter a store name or URL to get started.',
    icon: IconSearch,
  },
  validating: {
    title: 'Validating store',
    message: 'Checking the submitted store details...',
    icon: IconShield,
  },
  queued: {
    title: 'Research queued',
    message: 'Your research request is waiting to start.',
    icon: IconClock,
  },
  crawling: {
    title: 'Research in progress',
    message: 'Collecting information from accessible public pages.',
    icon: IconBolt,
  },
  processing: {
    title: 'Processing results',
    message: 'Organising the collected research information.',
    icon: IconClock,
  },
  succeeded: {
    title: 'Research completed',
    message: 'The research process has completed.',
    icon: IconCheck,
  },
  blocked: {
    title: 'Access blocked',
    message: 'The website could not be accessed. Try another public store URL.',
    icon: IconAlert,
  },
  unavailable: {
    title: 'Service unavailable',
    message: 'The research service is currently unavailable. Please try again later.',
    icon: IconAlert,
  },
  failed: {
    title: 'Research failed',
    message: 'Something went wrong. Please try again.',
    icon: IconAlert,
  },
};

export default function ResearchStatus({
  status = 'idle',
  jobId = null,
  jobInfo = null,
  errorMessage = null,
  onRetry = null,
}) {
  const currentStatus = statusMessages[status] || {
    title: 'Unknown status',
    message: 'The research status is not recognised. Please try again later.',
    icon: IconInfo,
  };

  const Icon = currentStatus.icon;
  const showRetry = (status === 'failed' || status === 'unavailable') && typeof onRetry === 'function';
  const hasProgress = typeof jobInfo?.progress === 'number' && status !== 'idle';

  return (
    <section className={`research-status research-status--${status}`} aria-live="polite">
      <span className="research-status__icon">
        <Icon size={14} />
      </span>
      <div className="research-status__body">
        <div className="research-status__content">
          <h3 className="research-status__title">{currentStatus.title}</h3>
          <p className="research-status__message">{errorMessage || currentStatus.message}</p>
          {jobId && (
            <span className="research-status__job-pill" title="Tracked job identifier">
              Job: <code>{jobId}</code>
            </span>
          )}
          {hasProgress && (
            <span className="research-status__progress-text">
              {Math.round(jobInfo.progress)}%
            </span>
          )}
        </div>
        {hasProgress && (
          <div className="research-status__progress-bar" aria-hidden="true">
            <div
              className="research-status__progress-fill"
              style={{ width: `${Math.min(100, Math.max(0, jobInfo.progress))}%` }}
            />
          </div>
        )}
      </div>
      {showRetry && (
        <button
          type="button"
          className="button button--secondary button--sm"
          onClick={onRetry}
        >
          <IconRefresh size={12} />
          <span>Retry</span>
        </button>
      )}
    </section>
  );
}
