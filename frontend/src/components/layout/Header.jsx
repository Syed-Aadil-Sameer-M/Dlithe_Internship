import { IconMenu } from '../common/Icons.jsx';
import './Header.css';

/** Sticky top bar: mobile menu trigger, branding, page title and actions. */
export default function Header({
  appName,
  pageTitle,
  onMenuClick,
  isMenuOpen,
  menuControls,
  menuButtonRef,
  actions,
}) {
  return (
    <header className="header">
      <div className="header__inner">
        <button
          ref={menuButtonRef}
          type="button"
          className="icon-button header__menu"
          onClick={onMenuClick}
          aria-label="Open navigation menu"
          aria-expanded={isMenuOpen}
          aria-controls={menuControls}
        >
          <IconMenu size={16} />
        </button>

        <div className="header__titles">
          <p className="header__product">{appName}</p>
          <p className="header__title">{pageTitle}</p>
        </div>

        <div className="header__actions">{actions}</div>
      </div>
    </header>
  );
}
