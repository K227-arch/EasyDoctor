import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api } from '../api/client.js';
import CategoryMedia from '../components/CategoryMedia.jsx';
import HeroCarousel from '../components/HeroCarousel.jsx';
import Reveal from '../components/Reveal.jsx';
import { useT } from '../i18n/TranslationContext.jsx';
import PublicLayout from '../layouts/PublicLayout.jsx';

const REGISTER_URL = '/accounts/register/';
const PROFESSIONAL_REGISTER_URL = '/accounts/register/professional/';
// Cards without a description list this many of their services, as the old page.
const SERVICE_HIGHLIGHTS_PER_CATEGORY = 3;
// Cards in a row appear one after another.
const stagger = (index, perRow = 3) => (index % perRow) * 90;

function ServiceCard({ category }) {
  const highlights = category.services.slice(0, SERVICE_HIGHLIGHTS_PER_CATEGORY);
  return (
    <article className="ed-card service-card h-100">
      <CategoryMedia category={category} />
      <h3 className="card-title-ed">{category.name}</h3>
      {category.description ? (
        <p className="service-description">{category.description}</p>
      ) : highlights.length > 0 && (
        <ul className="service-highlights">
          {highlights.map((service) => <li key={service.id}>{service.name}</li>)}
        </ul>
      )}
    </article>
  );
}

function Services({ categories }) {
  const { t } = useT();
  if (categories === null) return null; // still loading
  if (!categories.length) {
    return (
      <div className="empty-state">
        <i className="bi bi-clipboard2-heart" aria-hidden="true"></i>
        <p className="mb-0">{t('Our home healthcare services will be listed here soon.')}</p>
      </div>
    );
  }
  return (
    <div className="row g-4">
      {categories.map((category, index) => (
        <Reveal key={category.id} className="col-sm-6 col-md-4" delay={stagger(index)}>
          <ServiceCard category={category} />
        </Reveal>
      ))}
    </div>
  );
}

const STEPS = [
  { icon: 'bi-search-heart', titleKey: 'Find a Service', textKey: 'Choose the healthcare service you need.' },
  { icon: 'bi-person-check', titleKey: 'Connect with a Professional', textKey: 'Browse verified professionals offering that service.' },
  { icon: 'bi-calendar2-heart', titleKey: 'Book a Home Visit', textKey: 'Select an available time and request an appointment.' },
];

/* The landing page, as pages/home.html, with the rotating hero photo and scroll reveals. */
export default function HomePage() {
  const { t } = useT();
  const location = useLocation();
  const [categories, setCategories] = useState(null);

  useEffect(() => {
    let current = true;
    api('/api/service-categories/')
      .then((data) => { if (current) setCategories(data.categories); })
      .catch(() => { if (current) setCategories([]); });
    return () => { current = false; };
  }, []);

  // Opened at /#services (or another section) from another page: go there
  // once the services, which change the page height, have loaded.
  useEffect(() => {
    if (categories === null || !location.hash) return;
    document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [categories]);

  return (
    <PublicLayout title="EasyDoctor | Trusted Home Healthcare in Uganda" bodyClass="page-home" floatingNavbar>
      {/* ---------------------------------------------------------- Hero */}
      <HeroCarousel id="top" labelledBy="hero-heading">
        {(caption) => (
          <div className="container hero-content">
            <div className="row">
              <div className="col-lg-7 col-xl-6">
                <span className="eyebrow"><i className="bi bi-house-heart" aria-hidden="true"></i> {t('Home healthcare in Uganda')}</span>
                <h1 id="hero-heading" className="hero-title">
                  {t('Find Trusted Care.')}<br />
                  <span className="text-forest">{t('Connect with Professionals.')}</span>
                </h1>
                <p className="hero-lead">
                  {t('Access trusted healthcare professionals who bring quality healthcare services to your home.')}
                </p>
                <div className="hero-actions">
                  <a className="btn btn-ed-primary btn-lg" href={REGISTER_URL}>{t('Get Started')} <i className="bi bi-arrow-right" aria-hidden="true"></i></a>
                  <a className="btn btn-ed-outline-light btn-lg" href="#services">{t('Explore Services')}</a>
                </div>
                <p key={caption.key} className="hero-caption">
                  <i className="bi bi-house-heart" aria-hidden="true"></i> {`${caption.title} · ${caption.text}`}
                </p>
              </div>
            </div>
          </div>
        )}
      </HeroCarousel>

      {/* The hero's feature ticks, in a slim row below it */}
      <section className="hero-ticks" aria-label="Why EasyDoctor">
        <div className="container">
          <ul className="hero-points">
            <li><i className="bi bi-patch-check-fill" aria-hidden="true"></i> {t('Verified professionals')}</li>
            <li><i className="bi bi-calendar2-check-fill" aria-hidden="true"></i> {t('Visits at a time that suits you')}</li>
            <li><i className="bi bi-house-check-fill" aria-hidden="true"></i> {t('Care in your own home')}</li>
          </ul>
        </div>
      </section>

      {/* --------------------------------------------------------- About */}
      <section className="section section-light" id="about" aria-labelledby="about-heading">
        <div className="container">
          <div className="row align-items-center g-4 g-lg-5">
            <Reveal className="col-lg-5">
              <span className="eyebrow">{t('About EasyDoctor')}</span>
              <h2 id="about-heading" className="section-title">{t('Quality healthcare, brought to your door')}</h2>
              <p className="section-lead">
                {t('EasyDoctor connects patients with verified healthcare professionals who offer home healthcare services. Instead of travelling and waiting at a facility, you can find the right professional and receive care in the comfort of your home.')}
              </p>
              <p className="text-muted-ed mb-0">
                {t('For healthcare professionals, EasyDoctor opens up flexible work: choose the services you offer, set your own availability and reach patients who need you.')}
              </p>
            </Reveal>
            <div className="col-lg-7">
              <div className="row g-4">
                <Reveal className="col-md-6">
                  <article className="ed-card h-100">
                    <span className="icon-tile"><i className="bi bi-people" aria-hidden="true"></i></span>
                    <h3 className="card-title-ed">{t('For patients and families')}</h3>
                    <ul className="check-list">
                      <li>{t('Professionals verified before they appear on EasyDoctor')}</li>
                      <li>{t('A wide range of care at home')}</li>
                      <li>{t('Visits at a time that works for you')}</li>
                    </ul>
                  </article>
                </Reveal>
                <Reveal className="col-md-6" delay={90}>
                  <article className="ed-card h-100">
                    <span className="icon-tile"><i className="bi bi-briefcase" aria-hidden="true"></i></span>
                    <h3 className="card-title-ed">{t('For healthcare professionals')}</h3>
                    <ul className="check-list">
                      <li>{t('Flexible work that fits your schedule')}</li>
                      <li>{t('Offer the services within your scope')}</li>
                      <li>{t('Connect with patients in your area')}</li>
                    </ul>
                  </article>
                </Reveal>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ------------------------------------------------------ Services */}
      <section className="section" id="services" aria-labelledby="services-heading">
        <div className="container">
          <Reveal className="section-header">
            <span className="eyebrow">{t('Home healthcare services')}</span>
            <h2 id="services-heading" className="section-title">{t('Care for every stage of life')}</h2>
            <p className="section-lead">
              {t('Choose from a range of services delivered by qualified professionals in your home.')}
            </p>
          </Reveal>
          <Services categories={categories} />
        </div>
      </section>

      {/* -------------------------------------------------- How it works */}
      <section className="section section-light" id="how-it-works" aria-labelledby="how-heading">
        <div className="container">
          <Reveal className="section-header">
            <span className="eyebrow">{t('How it works')}</span>
            <h2 id="how-heading" className="section-title">{t('Care at home in three simple steps')}</h2>
          </Reveal>
          <ol className="steps row g-4 list-unstyled">
            {STEPS.map((step, index) => (
              <Reveal as="li" key={step.titleKey} className="col-md-4" delay={stagger(index)}>
                <div className="step ed-card h-100">
                  <span className="step-number" aria-hidden="true">{index + 1}</span>
                  <span className="icon-tile"><i className={`bi ${step.icon}`} aria-hidden="true"></i></span>
                  <h3 className="card-title-ed">{t(step.titleKey)}</h3>
                  <p className="mb-0">{t(step.textKey)}</p>
                </div>
              </Reveal>
            ))}
          </ol>
        </div>
      </section>

      {/* ------------------------------------------------ Call to action */}
      <section className="section" aria-labelledby="cta-heading">
        <div className="container">
          <Reveal className="cta-panel">
            <div className="row align-items-center g-4">
              <div className="col-lg-7">
                <h2 id="cta-heading" className="cta-title">{t('Ready for care at home, or ready to provide it?')}</h2>
                <p className="cta-text mb-0">
                  {t('Patients can find trusted professionals for home visits. Healthcare professionals can join EasyDoctor and work on their own schedule.')}
                </p>
              </div>
              <div className="col-lg-5">
                <div className="cta-actions">
                  <a className="btn btn-ed-light btn-lg" href="#services">
                    <i className="bi bi-search" aria-hidden="true"></i> {t('Find Healthcare')}
                  </a>
                  <a className="btn btn-ed-outline-light btn-lg" href={PROFESSIONAL_REGISTER_URL}>{t('Join as a Professional')}</a>
                </div>
              </div>
            </div>
          </Reveal>
        </div>
      </section>
    </PublicLayout>
  );
}
