import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ThemeToggle from './ThemeToggle.jsx';

describe('ThemeToggle Component & Theme Switching', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    document.documentElement.removeAttribute('data-theme');
  });

  it('renders correctly with light theme mode (showing moon icon and dark switch label)', () => {
    const handleToggle = vi.fn();
    render(<ThemeToggle theme="light" onToggle={handleToggle} />);

    const button = screen.getByRole('button', { name: /switch to dark theme/i });
    expect(button).toBeInTheDocument();
    expect(button).toHaveAttribute('title', 'Switch to dark theme');
  });

  it('renders correctly with dark theme mode (showing sun icon and light switch label)', () => {
    const handleToggle = vi.fn();
    render(<ThemeToggle theme="dark" onToggle={handleToggle} />);

    const button = screen.getByRole('button', { name: /switch to light theme/i });
    expect(button).toBeInTheDocument();
    expect(button).toHaveAttribute('title', 'Switch to light theme');
  });

  it('invokes onToggle callback when clicked by the user', async () => {
    const user = userEvent.setup();
    const handleToggle = vi.fn();

    render(<ThemeToggle theme="light" onToggle={handleToggle} />);

    const button = screen.getByRole('button', { name: /switch to dark theme/i });
    await user.click(button);

    expect(handleToggle).toHaveBeenCalledTimes(1);
  });
});
