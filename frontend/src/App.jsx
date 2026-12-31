import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import AppShell from './components/layout/AppShell.jsx';
import SearchBar from './components/common/SearchBar.jsx';
import ThemeToggle from './components/common/ThemeToggle.jsx';
import {
  IconCpu,
  IconFileText,
  IconHome,
  IconPackage,
  IconShield,
  IconStore,
} from './components/common/Icons.jsx';
import { ResearchProvider } from './context/ResearchContext.jsx';
import useResearch from './hooks/useResearch.js';
import DashboardPage from './pages/dashboard/DashboardPage.jsx';
import StoreProfilePage from './pages/store-profile/StoreProfilePage.jsx';
import ProductsPage from './pages/products/ProductsPage.jsx';
import PlatformTechPage from './pages/platform-tech/PlatformTechPage.jsx';
import EvidenceContactsPage from './pages/evidence-contacts/EvidenceContactsPage.jsx';
import ExportsReportsPage from './pages/exports-reports/ExportsReportsPage.jsx';

const APP_NAME = 'Store Research Tool';

const NAV_ITEMS = [
  { id: 'dashboard', path: '/dashboard', label: 'Dashboard', icon: IconHome },
  { id: 'store-profile', path: '/store-profile', label: 'Store Profile', icon: IconStore },
  { id: 'products', path: '/products', label: 'Products', icon: IconPackage },
  { id: 'platform-tech', path: '/platform-tech', label: 'Platform & Tech', icon: IconCpu },
  { id: 'evidence-contacts', path: '/evidence-contacts', label: 'Evidence & Contacts', icon: IconShield },
  { id: 'reports', path: '/reports', label: 'Exports & Reports', icon: IconFileText },
];

function getPageTitle(pathname) {
  switch (pathname) {
    case '/store-profile':
      return 'Store Profile';
    case '/products':
      return 'Products & Pricing';
    case '/platform-tech':
      return 'Platform & Technology';
    case '/evidence-contacts':
      return 'Evidence & Contacts';
    case '/reports':
      return 'Reports & Exports';
    case '/dashboard':
    default:
      return 'Store Research Dashboard';
  }
}

function MainLayout() {
  const location = useLocation();
  const {
    storeInput,
    setStoreInput,
    error,
    setError,
    loading,
    handleSearch,
    theme,
    toggleTheme,
    result,
  } = useResearch();

  const pageTitle = getPageTitle(location.pathname);

  // Add badge indication to nav items if there is active research data
  const navItemsWithBadges = NAV_ITEMS.map((item) => {
    if (item.id === 'dashboard') return item;
    return {
      ...item,
      badge: !result ? 'No Data' : undefined,
    };
  });

  const headerActions = (
    <>
      <SearchBar
        id="header-search"
        compact
        placeholder="Quick store search..."
        buttonLabel="Search"
        value={storeInput}
        onChange={(e) => {
          setStoreInput(e.target.value);
          if (error) setError('');
        }}
        onSubmit={handleSearch}
        loading={loading}
      />
      <ThemeToggle theme={theme} onToggle={toggleTheme} />
    </>
  );

  return (
    <AppShell
      appName={APP_NAME}
      pageTitle={pageTitle}
      navItems={navItemsWithBadges}
      headerActions={headerActions}
    />
  );
}

export default function App() {
  return (
    <ResearchProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<MainLayout />}>
            <Route index element={<Navigate to="/dashboard" replace />} />
            <Route path="dashboard" element={<DashboardPage />} />
            <Route path="store-profile" element={<StoreProfilePage />} />
            <Route path="products" element={<ProductsPage />} />
            <Route path="platform-tech" element={<PlatformTechPage />} />
            <Route path="evidence-contacts" element={<EvidenceContactsPage />} />
            <Route path="reports" element={<ExportsReportsPage />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </ResearchProvider>
  );
}
