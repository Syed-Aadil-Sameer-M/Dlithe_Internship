import { useNavigate } from 'react-router-dom';
import SectionCard from '../../components/common/SectionCard.jsx';
import StatusBadge from '../../components/common/StatusBadge.jsx';
import EmptyState from '../../components/common/EmptyState.jsx';
import { IconExternalLink, IconPackage } from '../../components/common/Icons.jsx';
import useResearch from '../../hooks/useResearch.js';
import './ProductsPage.css';

/** Displays extracted store products, pricing, and availability according to DEV3 contract. */
export default function ProductsPage({ products: propProducts }) {
  const navigate = useNavigate();
  const { result } = useResearch();

  const products = propProducts !== undefined ? propProducts : result?.products;
  const hasProducts = Array.isArray(products) && products.length > 0;

  if (!result && propProducts === undefined) {
    return (
      <SectionCard
        id="products"
        title="Products & Pricing"
        description="Extracted publicly visible product titles, pricing, descriptions, and stock availability from scanned pages."
        icon={IconPackage}
      >
        <EmptyState
          icon={IconPackage}
          title="No products extracted yet"
          description="Enter a store name or domain on the Dashboard to scan for publicly listed products and pricing."
        >
          <button
            type="button"
            className="button button--primary button--sm"
            onClick={() => navigate('/dashboard')}
            style={{ marginTop: '8px' }}
          >
            Go to Dashboard
          </button>
        </EmptyState>
      </SectionCard>
    );
  }

  return (
    <SectionCard
      id="products"
      title="Sample Products & Pricing"
      description="Extracted publicly visible product titles, pricing, descriptions, and stock availability from scanned collection/product pages."
      icon={IconPackage}
      badge={
        <span className="badge badge--not-observed">
          {hasProducts ? `${products.length} Items` : '0 Observed'}
        </span>
      }
    >
      {hasProducts ? (
        <div className="products-table-container">
          <table className="products-table">
            <thead>
              <tr>
                <th scope="col">Product Title</th>
                <th scope="col">Description</th>
                <th scope="col">Price</th>
                <th scope="col">Orig. Price</th>
                <th scope="col">Disc. Price</th>
                <th scope="col">Currency</th>
                <th scope="col">Availability</th>
                <th scope="col">Page Link</th>
              </tr>
            </thead>
            <tbody>
              {products.map((item, index) => {
                const itemKey = item.url || (item.title ? `${item.title}-${index}` : index);
                const hasPrice = item.price !== undefined && item.price !== null;
                const hasOriginal = item.original_price !== undefined && item.original_price !== null;
                const hasDiscount = item.discount_price !== undefined && item.discount_price !== null;

                return (
                  <tr key={itemKey}>
                    <td className="products-table__title">
                      {item.title ? item.title : '—'}
                    </td>
                    <td className="products-table__desc-cell">
                      <span className="products-table__desc" title={item.description || ''}>
                        {item.description ? item.description : '—'}
                      </span>
                    </td>
                    <td className="products-table__price">
                      {hasPrice ? item.price : '—'}
                    </td>
                    <td className="products-table__price-orig">
                      {hasOriginal ? item.original_price : '—'}
                    </td>
                    <td className="products-table__price-discount">
                      {hasDiscount ? item.discount_price : '—'}
                    </td>
                    <td className="products-table__currency">{item.currency || '—'}</td>
                    <td>
                      <StatusBadge status={item.availability || 'Not observed'} />
                    </td>
                    <td>
                      {item.url ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="products-table__link"
                        >
                          <span>View</span>
                          <IconExternalLink size={12} />
                        </a>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState
          icon={IconPackage}
          title="No products extracted from public pages"
          description="0 product cards or JSON-LD catalog records were observed on the visited pages for this store."
        />
      )}
    </SectionCard>
  );
}
