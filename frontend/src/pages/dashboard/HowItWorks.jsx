import './HowItWorks.css';

/** 3-step workflow guidance cards. */
export default function HowItWorks({ title, steps }) {
  return (
    <section className="how-it-works" aria-labelledby="how-it-works-title">
      <h2 id="how-it-works-title" className="section-heading">
        {title}
      </h2>
      <ol className="how-it-works__list">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <li key={step.id} className="how-it-works__step">
              <span className="how-it-works__icon">
                <Icon size={15} />
              </span>
              <h3 className="how-it-works__title">{step.title}</h3>
              <p className="how-it-works__text">{step.description}</p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
