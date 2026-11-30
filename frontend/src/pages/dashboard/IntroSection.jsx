import { IconInfo } from '../../components/common/Icons.jsx';
import './IntroSection.css';

/** Page banner: headline, description and status badge. */
export default function IntroSection({ eyebrow, title, description, note }) {
  return (
    <section className="intro" aria-labelledby="intro-title">
      {eyebrow && <p className="intro__eyebrow">{eyebrow}</p>}
      <h1 id="intro-title" className="intro__title">
        {title}
      </h1>
      <p className="intro__description">{description}</p>
      {note && (
        <p className="intro__note">
          <IconInfo size={13} />
          <span>{note}</span>
        </p>
      )}
    </section>
  );
}
