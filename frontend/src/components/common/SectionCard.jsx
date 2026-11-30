import './SectionCard.css';

/** Card wrapper for a dashboard section with heading, icon, description, optional badge/action, and children. */
export default function SectionCard({
  id,
  title,
  description,
  icon: Icon,
  badge,
  actions,
  children,
}) {
  const headingId = `${id}-title`;

  return (
    <section id={id} className="section-card" aria-labelledby={headingId}>
      <div className="section-card__header">
        <div className="section-card__header-left">
          {Icon && (
            <span className="section-card__icon">
              <Icon size={15} />
            </span>
          )}
          <div>
            <h2 id={headingId} className="section-card__title">
              {title}
            </h2>
            {description && <p className="section-card__description">{description}</p>}
          </div>
        </div>
        {(badge || actions) && (
          <div className="section-card__header-right">
            {badge}
            {actions}
          </div>
        )}
      </div>
      {children}
    </section>
  );
}
