import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import SearchBar from './SearchBar.jsx';
import {
  EMPTY_INPUT_ERROR,
  INVALID_URL_ERROR,
  INVALID_INPUT_ERROR,
} from '../../utils/urlValidation.js';

describe('SearchBar Component (Input Validation & Interaction)', () => {
  it('renders input field with default label, placeholder, and search button', () => {
    render(<SearchBar placeholder="e.g. store name or https://example.com" />);

    const input = screen.getByRole('textbox', { name: /store name or website url/i });
    expect(input).toBeInTheDocument();
    expect(input).toHaveAttribute('placeholder', 'e.g. store name or https://example.com');

    const submitBtn = screen.getByRole('button', { name: /research store/i });
    expect(submitBtn).toBeInTheDocument();
  });

  describe('Empty and whitespace-only input validation', () => {
    it('displays error and focuses input when submitting an empty string without calling onSubmit', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      // Submit without typing
      await user.click(submitBtn);

      const errorMessage = screen.getByRole('alert');
      expect(errorMessage).toBeInTheDocument();
      expect(errorMessage).toHaveTextContent(EMPTY_INPUT_ERROR);
      expect(input).toHaveAttribute('aria-invalid', 'true');
      expect(input).toHaveFocus();
      expect(handleSubmit).not.toHaveBeenCalled();
    });

    it('rejects input containing only whitespace characters and does not invoke onSubmit', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, '    ');
      await user.click(submitBtn);

      const errorMessage = screen.getByRole('alert');
      expect(errorMessage).toBeInTheDocument();
      expect(errorMessage).toHaveTextContent(EMPTY_INPUT_ERROR);
      expect(input).toHaveAttribute('aria-invalid', 'true');
      expect(handleSubmit).not.toHaveBeenCalled();
    });
  });

  describe('Incomplete and invalid input rejection', () => {
    it.each([
      ['h', INVALID_INPUT_ERROR],
      ['www', INVALID_URL_ERROR],
      ['www.', INVALID_URL_ERROR],
      ['http://', INVALID_URL_ERROR],
      ['https://', INVALID_URL_ERROR],
      ['http://hello', INVALID_URL_ERROR],
      ['ftp://example.com', INVALID_URL_ERROR],
      ['example..com', INVALID_URL_ERROR],
    ])('rejects invalid input "%s", shows validation message, and prevents submission', async (invalidInput, expectedError) => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, invalidInput);
      await user.click(submitBtn);

      const errorMessage = screen.getByRole('alert');
      expect(errorMessage).toBeInTheDocument();
      expect(errorMessage).toHaveTextContent(expectedError);
      expect(input).toHaveAttribute('aria-invalid', 'true');
      expect(handleSubmit).not.toHaveBeenCalled();
    });

    it('clears internal error state once the user begins typing new input', async () => {
      const user = userEvent.setup();

      render(<SearchBar />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      // Trigger empty validation error
      await user.click(submitBtn);
      expect(screen.getByRole('alert')).toBeInTheDocument();

      // Typing new text clears the error
      await user.type(input, 'e');
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(input).not.toHaveAttribute('aria-invalid');
    });

    it('renders controlled error message passed as prop', () => {
      render(
        <SearchBar
          value="invalid-domain"
          error="Custom server validation error"
        />
      );

      const errorAlert = screen.getByRole('alert');
      expect(errorAlert).toBeInTheDocument();
      expect(errorAlert).toHaveTextContent('Custom server validation error');

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      expect(input).toHaveAttribute('aria-invalid', 'true');
    });
  });

  describe('Valid plain store name acceptance (NO URL invention)', () => {
    it.each([
      ['Nike'],
      ['Amazon'],
      ['Flipkart'],
      ['Myntra'],
    ])('accepts store name "%s", preserves name, does NOT convert to URL, and invokes onSubmit', async (storeName) => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, storeName);
      await user.click(submitBtn);

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledTimes(1);
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        storeName,
        expect.objectContaining({
          type: 'store_name',
          storeName,
          value: storeName,
          normalizedUrl: null,
          isValid: true,
        })
      );
    });

    it('trims leading/trailing whitespace around store names before calling onSubmit', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });

      await user.type(input, '   Nike   {enter}');

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledTimes(1);
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        'Nike',
        expect.objectContaining({
          type: 'store_name',
          storeName: 'Nike',
          normalizedUrl: null,
        })
      );
    });
  });

  describe('Valid website URL and domain submission and normalization', () => {
    it('accepts domain without protocol and normalizes to https:// before invoking onSubmit', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, 'example.com');
      await user.click(submitBtn);

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledTimes(1);
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        'https://example.com',
        expect.objectContaining({
          type: 'url',
          normalizedUrl: 'https://example.com',
          storeName: null,
          isValid: true,
        })
      );
    });

    it('accepts "Nike.com" and normalizes to "https://nike.com"', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, 'Nike.com');
      await user.click(submitBtn);

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        'https://nike.com',
        expect.objectContaining({
          type: 'url',
          normalizedUrl: 'https://nike.com',
        })
      );
    });

    it('accepts a fully-qualified HTTPS store URL and preserves https:// protocol', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      const submitBtn = screen.getByRole('button', { name: /research store/i });

      await user.type(input, 'https://www.nike.com');
      await user.click(submitBtn);

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledTimes(1);
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        'https://www.nike.com',
        expect.objectContaining({
          type: 'url',
          normalizedUrl: 'https://www.nike.com',
        })
      );
    });

    it('accepts domain with path and whitespace and normalizes correctly on Enter key press', async () => {
      const user = userEvent.setup();
      const handleSubmit = vi.fn();

      render(<SearchBar onSubmit={handleSubmit} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });

      await user.type(input, '   allbirds.com/shoes   {enter}');

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      expect(handleSubmit).toHaveBeenCalledWith(
        expect.anything(),
        'https://allbirds.com/shoes',
        expect.objectContaining({
          type: 'url',
          normalizedUrl: 'https://allbirds.com/shoes',
        })
      );
    });
  });

  describe('Loading and disabled state', () => {
    it('disables input and submit button while search is loading', () => {
      render(<SearchBar loading={true} />);

      const input = screen.getByRole('textbox', { name: /store name or website url/i });
      expect(input).toBeDisabled();

      const submitBtn = screen.getByRole('button', { name: /researching/i });
      expect(submitBtn).toBeDisabled();
      expect(submitBtn).toHaveTextContent('Researching...');
    });
  });
});
