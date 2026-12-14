import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

// Automatically clean up rendered React DOM elements after each test
afterEach(() => {
  cleanup();
});
