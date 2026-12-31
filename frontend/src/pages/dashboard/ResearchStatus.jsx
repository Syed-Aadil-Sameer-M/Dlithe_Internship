import {
  IconAlert,
  IconBolt,
  IconCheck,
  IconClock,
  IconInfo,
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

export default function ResearchStatus({ status = 'idle' }) {
  const currentStatus = statusMessages[status] || {
    title: 'Unknown status',
    message: 'The research status is not recognised. Please try again later.',
    icon: IconInfo,
  };

  const Icon = currentStatus.icon;

  return (
    <section className={`research-status research-status--${status}`} aria-live="polite">
      <span className="research-status__icon">
        <Icon size={14} />
      </span>
      <div className="research-status__content">
        <h3 className="research-status__title">{currentStatus.title}</h3>
        <p className="research-status__message">{currentStatus.message}</p>
      </div>
    </section>
  );
}
