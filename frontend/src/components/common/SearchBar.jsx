import { useRef, useState } from 'react';
import { IconAlert, IconInfo, IconSearch } from './Icons.jsx';
import { validateSearchInput, EMPTY_INPUT_ERROR } from '../../utils/urlValidation.js';
import './SearchBar.css';

/**
 * Store name / URL search form with validation and loading indicator.
 * Supports BOTH store names and website URLs.
 * Supports controlled or uncontrolled input mode.
 */
export default function SearchBar({
  id = 'store-search',
  label = 'Store Name or Website URL',
  placeholder = 'e.g. store name or https://example.com',
  buttonLabel = 'Research Store',
  helperText,
  errorText = EMPTY_INPUT_ERROR,
  value: controlledValue,
  onChange: controlledOnChange,
  onSubmit,
  loading = false,
  error: controlledError,
  message,
  compact = false,
}) {
  const [internalValue, setInternalValue] = useState('');
  const [internalError, setInternalError] = useState('');
  const inputRef = useRef(null);

  const value = controlledValue !== undefined ? controlledValue : internalValue;
  const error = controlledError || internalError;

  const helperId = helperText ? `${id}-helper` : undefined;
  const errorId = `${id}-error`;
  const describedBy = [helperId, error ? errorId : null].filter(Boolean).join(' ') || undefined;

  function handleSubmit(event) {
    event.preventDefault();
    const validation = validateSearchInput(value);

    if (!validation.isValid) {
      const errMsg = validation.error || errorText;
      setInternalError(errMsg);
      inputRef.current?.focus();
      return;
    }

    setInternalError('');
    if (onSubmit) {
      onSubmit(event, validation.value, validation);
    }
  }

  function handleChange(event) {
    if (controlledOnChange) {
      controlledOnChange(event);
    } else {
      setInternalValue(event.target.value);
    }
    if (internalError) setInternalError('');
  }

  return (
    <div className={compact ? 'search-bar search-bar--compact' : 'search-bar'}>
      <form className="search-bar__form" onSubmit={handleSubmit} noValidate role="search">
        <label htmlFor={id} className={compact ? 'visually-hidden' : 'search-bar__label'}>
          {label}
        </label>

        <div className="search-bar__row">
          <div className="search-bar__field">
            {!compact && <IconSearch size={15} className="search-bar__icon" />}
            <input
              ref={inputRef}
              id={id}
              type="text"
              className="search-bar__input"
              value={value}
              onChange={handleChange}
              placeholder={placeholder}
              disabled={loading}
              autoComplete="off"
              spellCheck="false"
              aria-invalid={error ? true : undefined}
              aria-describedby={describedBy}
            />
          </div>

          {compact ? (
            <button
              type="submit"
              className="icon-button search-bar__icon-submit"
              disabled={loading}
              aria-label={buttonLabel}
              title={buttonLabel}
            >
              <IconSearch size={14} />
            </button>
          ) : (
            <button
              type="submit"
              className="button button--primary search-bar__submit"
              disabled={loading}
            >
              {loading ? 'Researching...' : buttonLabel}
            </button>
          )}
        </div>

        {error && (
          <p id={errorId} className="search-bar__error" role="alert">
            <IconAlert size={13} />
            <span>{error}</span>
          </p>
        )}

        {helperText && (
          <p id={helperId} className="search-bar__helper">
            {helperText}
          </p>
        )}
      </form>

      {!compact && (
        <div className="search-bar__message-region" aria-live="polite">
          {message && (
            <p className="search-bar__message">
              <IconInfo size={14} />
              <span>{message}</span>
            </p>
          )}
        </div>
      )}
    </div>
  );
}
