import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import ResearchStatus from './ResearchStatus.jsx';

describe('Status Badge Mapping (StatusBadge.jsx)', () => {
  describe('Agreed DEV3 / DEV5 status classes', () => {
    it('maps "Succeeded" and "Found" to badge--found', () => {
      const { rerender, container } = render(<StatusBadge status="Succeeded" />);
      expect(container.querySelector('.badge--found')).toBeInTheDocument();
      expect(screen.getByText('Succeeded')).toBeInTheDocument();

      rerender(<StatusBadge status="Found" />);
      expect(container.querySelector('.badge--found')).toBeInTheDocument();
      expect(screen.getByText('Found')).toBeInTheDocument();
    });

    it('maps "Blocked" to badge--blocked', () => {
      const { container } = render(<StatusBadge status="Blocked" />);
      expect(container.querySelector('.badge--blocked')).toBeInTheDocument();
      expect(screen.getByText('Blocked')).toBeInTheDocument();
    });

    it('maps "Unavailable" and "OutOfStock" to badge--unavailable', () => {
      const { rerender, container } = render(<StatusBadge status="Unavailable" />);
      expect(container.querySelector('.badge--unavailable')).toBeInTheDocument();
      expect(screen.getByText('Unavailable')).toBeInTheDocument();

      rerender(<StatusBadge status="OutOfStock" />);
      expect(container.querySelector('.badge--unavailable')).toBeInTheDocument();
      expect(screen.getByText('OutOfStock')).toBeInTheDocument();
    });

    it('maps "Failed" and "Error" to badge--error', () => {
      const { rerender, container } = render(<StatusBadge status="Failed" />);
      expect(container.querySelector('.badge--error')).toBeInTheDocument();
      expect(screen.getByText('Failed')).toBeInTheDocument();

      rerender(<StatusBadge status="Error" />);
      expect(container.querySelector('.badge--error')).toBeInTheDocument();
      expect(screen.getByText('Error')).toBeInTheDocument();
    });

    it('maps "Unverified" to badge--unverified', () => {
      const { container } = render(<StatusBadge status="Unverified" />);
      expect(container.querySelector('.badge--unverified')).toBeInTheDocument();
      expect(screen.getByText('Unverified')).toBeInTheDocument();
    });

    it('maps "Not observed" and unknown statuses to neutral badge--not-observed', () => {
      const { rerender, container } = render(<StatusBadge status="Not observed" />);
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(screen.getByText('Not observed')).toBeInTheDocument();

      // Missing status defaults cleanly
      rerender(<StatusBadge status={null} />);
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(screen.getByText('Not observed')).toBeInTheDocument();

      // Custom/in-progress statuses fallback to neutral badge
      rerender(<StatusBadge status="Queued" />);
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(screen.getByText('Queued')).toBeInTheDocument();
    });

    it('supports custom label override while preserving semantic status styling', () => {
      const { container } = render(<StatusBadge status="Found" label="Shopify Verified" />);
      expect(container.querySelector('.badge--found')).toBeInTheDocument();
      expect(screen.getByText('Shopify Verified')).toBeInTheDocument();
      expect(screen.getByTitle('Status: Shopify Verified')).toBeInTheDocument();
    });

    it('supports all six canonical D3 statuses with distinct CSS classes', () => {
      const canonicals = [
        { status: 'Found', expectedClass: 'badge--found' },
        { status: 'Not observed', expectedClass: 'badge--not-observed' },
        { status: 'Unavailable', expectedClass: 'badge--unavailable' },
        { status: 'Unverified', expectedClass: 'badge--unverified' },
        { status: 'Blocked', expectedClass: 'badge--blocked' },
        { status: 'Error', expectedClass: 'badge--error' },
      ];

      canonicals.forEach(({ status, expectedClass }) => {
        const { container } = render(<StatusBadge status={status} />);
        expect(container.querySelector(`.${expectedClass}`)).toBeInTheDocument();
        expect(screen.getByText(status)).toBeInTheDocument();
      });
    });

    it('supports NOT_FOUND and not_found as backward-compatible alias for "Not observed"', () => {
      const { rerender, container } = render(<StatusBadge status="NOT_FOUND" />);
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(screen.getByText('Not observed')).toBeInTheDocument();

      rerender(<StatusBadge status="not_found" />);
      expect(container.querySelector('.badge--not-observed')).toBeInTheDocument();
      expect(screen.getByText('Not observed')).toBeInTheDocument();
    });
  });
});

describe('Research Status Mapping (ResearchStatus.jsx)', () => {
  it('correctly maps "queued" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="queued" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Research queued');
    expect(screen.getByText('Your research request is waiting to start.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--queued')).toBeInTheDocument();
  });

  it('correctly maps "crawling" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="crawling" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Research in progress');
    expect(screen.getByText('Collecting information from accessible public pages.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--crawling')).toBeInTheDocument();
  });

  it('correctly maps "processing" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="processing" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Processing results');
    expect(screen.getByText('Organising the collected research information.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--processing')).toBeInTheDocument();
  });

  it('correctly maps "succeeded" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="succeeded" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Research completed');
    expect(screen.getByText('The research process has completed.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--succeeded')).toBeInTheDocument();
  });

  it('correctly maps "blocked" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="blocked" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Access blocked');
    expect(screen.getByText('The website could not be accessed. Try another public store URL.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--blocked')).toBeInTheDocument();
  });

  it('correctly maps "unavailable" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="unavailable" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Service unavailable');
    expect(screen.getByText('The research service is currently unavailable. Please try again later.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--unavailable')).toBeInTheDocument();
  });

  it('correctly maps "failed" status title, message, and CSS modifier', () => {
    const { container } = render(<ResearchStatus status="failed" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Research failed');
    expect(screen.getByText('Something went wrong. Please try again.')).toBeInTheDocument();
    expect(container.querySelector('.research-status--failed')).toBeInTheDocument();
  });

  it('falls back gracefully to Unknown status when encountering an unmapped status', () => {
    render(<ResearchStatus status="unrecognized-state" />);
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent('Unknown status');
    expect(screen.getByText('The research status is not recognised. Please try again later.')).toBeInTheDocument();
  });
});
