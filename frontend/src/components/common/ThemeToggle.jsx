import { IconMoon, IconSun } from './Icons.jsx';

/** Icon button that switches between light and dark themes. */
export default function ThemeToggle({ theme, onToggle }) {
  const nextTheme = theme === 'dark' ? 'light' : 'dark';
  const label = `Switch to ${nextTheme} theme`;

  return (
    <button
      type="button"
      className="icon-button"
      onClick={onToggle}
      aria-label={label}
      title={label}
    >
      {theme === 'dark' ? <IconSun size={15} /> : <IconMoon size={15} />}
    </button>
  );
}
