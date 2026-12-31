import { useCallback, useRef, useState } from 'react';
import { Outlet } from 'react-router-dom';
import Header from './Header.jsx';
import Sidebar from './Sidebar.jsx';

const SIDEBAR_ID = 'app-sidebar';

/** Page frame: sidebar (drawer on mobile, rail on tablet, fixed on desktop), sticky header and content container. */
export default function AppShell({
  appName,
  navItems,
  pageTitle,
  headerActions,
  skipLinkLabel = 'Skip to main content',
  children,
}) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [sidebarExpanded, setSidebarExpanded] = useState(false);
  const menuButtonRef = useRef(null);

  const openDrawer = useCallback(() => setDrawerOpen(true), []);

  const closeDrawer = useCallback(() => {
    setDrawerOpen(false);
    menuButtonRef.current?.focus();
  }, []);

  const toggleSidebar = useCallback(() => setSidebarExpanded((value) => !value), []);

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        {skipLinkLabel}
      </a>

      <Sidebar
        id={SIDEBAR_ID}
        appName={appName}
        navItems={navItems}
        isOpen={drawerOpen}
        onClose={closeDrawer}
        isExpanded={sidebarExpanded}
        onToggleExpanded={toggleSidebar}
      />

      {drawerOpen && (
        <div className="app-shell__backdrop" onClick={closeDrawer} aria-hidden="true" />
      )}

      <div className="app-shell__body">
        <Header
          appName={appName}
          pageTitle={pageTitle}
          onMenuClick={openDrawer}
          isMenuOpen={drawerOpen}
          menuControls={SIDEBAR_ID}
          menuButtonRef={menuButtonRef}
          actions={headerActions}
        />
        <main id="main-content" className="app-shell__content" tabIndex={-1}>
          {children || <Outlet />}
        </main>
      </div>
    </div>
  );
}
