import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import FitScoreSection from './FitScoreSection.jsx';
import AiNarrativeSection from './AiNarrativeSection.jsx';
import {
  mockStoreProfile,
  mockWooCommerceProfile,
  mockMagentoProfile,
} from '../../services/mockApi.js';

describe('Day 11 Explainable Fit Score (FitScoreSection.jsx)', () => {
  it('renders backend score, rule version, coverage, contributing criteria, and excluded criteria', () => {
    render(<FitScoreSection fitScore={mockStoreProfile.fit_score} />);

    expect(screen.getByText('82')).toBeInTheDocument();
    expect(screen.getByText('/ 100')).toBeInTheDocument();
    expect(screen.getByText('Rule v1.0-fixture')).toBeInTheDocument();
    expect(screen.getByText('83%')).toBeInTheDocument();
    expect(screen.getAllByText('Strong Fit').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Contributing Criteria (5)')).toBeInTheDocument();
    expect(screen.getByText('Excluded Criteria (1)')).toBeInTheDocument();
    expect(screen.getByText('SMS Marketing & Opt-In')).toBeInTheDocument();
  });

  it('renders insufficient-data state cleanly when coverage is below minimum threshold', () => {
    render(<FitScoreSection fitScore={mockMagentoProfile.fit_score} />);

    expect(screen.getByText('Insufficient Data for Published Score')).toBeInTheDocument();
    expect(screen.getByText('33%')).toBeInTheDocument();
    expect(screen.getByText('Excluded Criteria (4)')).toBeInTheDocument();
  });

  it('displays pending state when backend fit_score is omitted without inventing a score', () => {
    render(<FitScoreSection fitScore={null} />);

    expect(screen.getByText('D4 Scoring Data Not Included in Response')).toBeInTheDocument();
    expect(screen.getByText(/frontend never computes or estimates fit scores locally/i)).toBeInTheDocument();
  });
});

describe('Day 12 AI Narrative & Limitations (AiNarrativeSection.jsx)', () => {
  it('renders validated AI narrative, model pill, scope note, evidenced gaps, and limitations', () => {
    render(<AiNarrativeSection narrative={mockStoreProfile.narrative} />);

    expect(screen.getByText('AI Narrative')).toBeInTheDocument();
    expect(screen.getByText('Validated AI Summary')).toBeInTheDocument();
    expect(screen.getByText(/Based on scanned public pages/i)).toBeInTheDocument();
    expect(screen.getByText('SMS Lifecycle Capture')).toBeInTheDocument();
    expect(screen.getByText(/bounded crawl window/i)).toBeInTheDocument();
  });

  it('renders deterministic fallback status clearly when AI falls back', () => {
    render(<AiNarrativeSection narrative={mockWooCommerceProfile.narrative} />);

    expect(screen.getByText('Deterministic Fallback')).toBeInTheDocument();
    expect(screen.getByText('Deterministic Template Summary')).toBeInTheDocument();
    expect(screen.getByText('deterministic-template-fallback')).toBeInTheDocument();
  });

  it('displays honest pending state when narrative is absent without fabricating marketing claims', () => {
    render(<AiNarrativeSection narrative={null} />);

    expect(screen.getByText('Narrative Pending')).toBeInTheDocument();
    expect(screen.getByText(/frontend does not generate independent marketing claims/i)).toBeInTheDocument();
  });
});
