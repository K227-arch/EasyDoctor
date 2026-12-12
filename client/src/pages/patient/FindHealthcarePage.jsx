import { useEffect, useState } from 'react';
import { api } from '../../api/client.js';
import AppLink from '../../components/AppLink.jsx';
import CategoryMedia from '../../components/CategoryMedia.jsx';
import Reveal from '../../components/Reveal.jsx';
import { useT } from '../../i18n/TranslationContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';

/* One category card, as in patients/find_healthcare.html, with its photo when it has one. */
function CategoryCard({ category }) {
  return (
    <article className="ed-card service-card h-100 d-flex flex-column" id={`category-${category.id}`}>
      <CategoryMedia category={category} />
      <h2 className="card-title-ed">{category.name}</h2>
      {category.description && <p className="service-description">{category.description}</p>}
      {category.services.length ? (
        <>
          <p className="service-explore-label">Explore services</p>
          <ul className="service-links">
            {category.services.map((service) => (
              <li key={service.id}>
                <AppLink href={`/patient/professionals/?service=${service.id}`}>
                  <span>{service.name}</span>
                  <i className="bi bi-arrow-right" aria-hidden="true"></i>
                </AppLink>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="text-muted-ed mb-0">No services are offered in this category yet.</p>
      )}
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
      {categories !== null && (categories.length ? (
        <div className="row g-4">
          {categories.map((category, index) => (
            <Reveal key={category.id} className="col-md-6 col-xxl-4" delay={(index % 3) * 90}>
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
