import { useEffect, useState } from 'react';
import { api } from '../../api/client.js';
import { categoryPhoto } from '../../assets/images/index.js';
import AppLink from '../../components/AppLink.jsx';
import Picture from '../../components/Picture.jsx';
import Reveal from '../../components/Reveal.jsx';
import { useT } from '../../i18n/TranslationContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';

// Services shown before "Show more", to keep the cards compact.
const SERVICES_SHOWN = 3;

/*
 * One category: its photo fills the whole card, with a navy gradient that
 * deepens behind the text so it stays readable. A category without a photo
 * gets the same card on a navy background with its icon.
 */
function CategoryCard({ category }) {
  const photo = categoryPhoto(category.name);
  const [expanded, setExpanded] = useState(false);
  const hidden = Math.max(0, category.services.length - SERVICES_SHOWN);
  const services = expanded ? category.services : category.services.slice(0, SERVICES_SHOWN);
  const listId = `category-${category.id}-services`;
  return (
    <article className={`care-card${photo ? ' has-photo' : ''}`} id={`category-${category.id}`}>
      {photo ? (
        <Picture photo={photo} className="care-card-photo" loading="lazy" style={{ objectPosition: photo.position }} />
      ) : (
        <i className={`bi ${category.icon} care-card-watermark`} aria-hidden="true"></i>
      )}
      <div className="care-card-body">
        {!photo && <span className="icon-tile care-card-icon"><i className={`bi ${category.icon}`} aria-hidden="true"></i></span>}
        <h2 className="care-card-title">{category.name}</h2>
        {category.description && <p className="care-card-text">{category.description}</p>}
        {category.services.length ? (
          <>
            <p className="care-card-label">Explore services</p>
            <ul className="care-card-links" id={listId}>
              {services.map((service) => (
                <li key={service.id}>
                  <AppLink href={`/patient/professionals/?service=${service.id}`}>
                    <span>{service.name}</span>
                    <i className="bi bi-arrow-right" aria-hidden="true"></i>
                  </AppLink>
                </li>
              ))}
            </ul>
            {hidden > 0 && (
              <button type="button" className="care-card-more" aria-expanded={expanded} aria-controls={listId}
                      onClick={() => setExpanded((value) => !value)}>
                {expanded ? 'Show fewer' : `Show ${hidden} more`}
                <i className={`bi ${expanded ? 'bi-chevron-up' : 'bi-chevron-down'}`} aria-hidden="true"></i>
              </button>
            )}
          </>
        ) : (
          <p className="care-card-text mb-0">No services are offered in this category yet.</p>
        )}
      </div>
    </article>
  );
}

/*
 * /patient/find-healthcare/: the service catalogue, each service linking to
 * the professionals who offer it. Data from /api/service-categories/.
 */
export default function FindHealthcarePage() {
  const [categories, setCategories] = useState(null);
  const { t } = useT();

  useEffect(() => {
    let current = true;
    api('/api/service-categories/')
      .then((data) => { if (current) setCategories(data.categories); })
      .catch(() => { if (current) setCategories([]); });
    return () => { current = false; };
  }, []);

  return (
    <PatientLayout
      active="services"
      title="Find Healthcare | EasyDoctor"
      pageTitle={t('Find Healthcare')}
      heading={t('Home healthcare services')}
      intro={<p className="app-page-intro">Choose the care you need to see the verified professionals who offer it.</p>}
    >
      {/* pattern-page: the slowly moving background pattern (easydoctor.css) */}
      <div className="pattern-page" aria-hidden="true"></div>
      {categories !== null && (categories.length ? (
        <div className="row g-3 g-lg-4">
          {categories.map((category, index) => (
            <Reveal key={category.id} variant="slide" className="col-sm-6 col-xl-4 col-xxl-3" delay={(index % 4) * 80}>
              <CategoryCard category={category} />
            </Reveal>
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <i className="bi bi-clipboard2-heart" aria-hidden="true"></i>
          <p className="mb-0">Home healthcare services will be listed here soon.</p>
        </div>
      ))}
    </PatientLayout>
  );
}
