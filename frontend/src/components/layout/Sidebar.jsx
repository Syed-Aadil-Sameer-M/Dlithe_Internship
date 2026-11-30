import { useEffect, useRef } from 'react';
import { NavLink } from 'react-router-dom';
import { IconChevronLeft, IconChevronRight, IconClose, IconLogo } from '../common/Icons.jsx';
import './Sidebar.css';

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Main navigation.
 * Mobile: slide-in drawer. Tablet: icon rail that can expand. Desktop: always expanded.
 */
export default function Sidebar({
  id,
  appName,
  navItems = [],
  isOpen,
  onClose,
  isExpanded,
  onToggleExpanded,
}) {
  const panelRef = useRef(null);
  const closeButtonRef = useRef(null);

  // While drawer is open: move focus into it, close on Escape, keep Tab inside.
  useEffect(() => {
    if (!isOpen) return undefined;
    closeButtonRef.current?.focus();

    function handleKeyDown(event) {
      if (event.key === 'Escape') {
        onClose();
        return;
      }
      if (event.key !== 'Tab' || !panelRef.current) return;

      const items = [...panelRef.current.querySelectorAll(FOCUSABLE)].filter(
        (el) => el.getClientRects().length > 0,
      );
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];

      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  const classNames = ['sidebar', isOpen && 'is-open', isExpanded && 'is-expanded']
    .filter(Boolean)
    .join(' ');

  return (
    <aside
      ref={panelRef}
      id={id}
      className={classNames}
      role={isOpen ? 'dialog' : undefined}
      aria-modal={isOpen ? true : undefined}
      aria-label={isOpen ? 'Navigation menu' : undefined}
    >
      <div className="sidebar__top">
        <div className="sidebar__brand">
          <span className="sidebar__logo">
            <IconLogo size={16} />
          </span>
          <span className="sidebar__name">{appName}</span>
        </div>

        <button
          ref={closeButtonRef}
          type="button"
          className="icon-button sidebar__close"
          onClick={onClose}
          aria-label="Close navigation menu"
        >
          <IconClose size={15} />
        </button>

        <button
          type="button"
          className="icon-button sidebar__toggle"
          onClick={onToggleExpanded}
          aria-expanded={isExpanded}
          aria-controls={id}
          aria-label={isExpanded ? 'Collapse sidebar' : 'Expand sidebar'}
        >
          {isExpanded ? <IconChevronLeft size={15} /> : <IconChevronRight size={15} />}
        </button>
      </div>

      <nav aria-label="Main">
        <ul className="sidebar__list">
          {navItems.map((item) => {
            const Icon = item.icon;
            const content = (
              <>
                <Icon size={15} />
                <span className="sidebar__label">{item.label}</span>
                {item.badge && <span className="sidebar__badge">{item.badge}</span>}
              </>
            );

            return (
              <li key={item.id}>
                <NavLink
                  to={item.path}
                  className={({ isActive }) => `sidebar__link ${isActive ? 'is-active' : ''}`}
                  title={item.label}
                  onClick={() => {
                    if (isOpen) onClose();
                  }}
                >
                  {content}
                </NavLink>
              </li>
            );
          })}
        </ul>
      </nav>
    </aside>
  );
}
