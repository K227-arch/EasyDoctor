import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { api, ApiError, loginUrl } from '../../api/client.js';
import AppLink from '../../components/AppLink.jsx';
import FormField, { FormErrors, initialValues, Widget } from '../../components/FormField.jsx';
import ProfessionalAvatar from '../../components/ProfessionalAvatar.jsx';
import { useCollapse } from '../../hooks/bootstrap.js';
import { useT } from '../../i18n/TranslationContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';

const PAGE_URL = '/patient/professionals/';

/*
 * The fields the old page's GET form sends, in page order. A checkbox is
 * only sent when ticked, as a browser does.
 */
const QUERY_FIELDS = ['q', 'service', 'district', 'professional_title', 'practice_type', 'available', 'available_date'];

function toQuery(values) {
  const params = new URLSearchParams();
  for (const name of QUERY_FIELDS) {
    if (name === 'available') {
      if (values.available) params.append('available', 'on');
    } else {
      params.append(name, values[name] ?? '');
    }
  }
  return params.toString();
}

function plural(count, suffix = 's') {
  return count === 1 ? '' : suffix;
}

/*
 * Five stars and the average, or "New" while a professional has no ratings
 * (EasyDoctor does not collect ratings yet, so every card shows "New").
 */
function StarRating({ rating = null, count = 0 }) {
  if (rating === null) {
    return (
      <p className="star-rating is-new" aria-label="No ratings yet">
        <span className="star-rating-stars" aria-hidden="true">
          {[0, 1, 2, 3, 4].map((i) => <i key={i} className="bi bi-star"></i>)}
        </span>
        <span className="star-rating-text" aria-hidden="true">New</span>
      </p>
    );
  }
  const rounded = Math.round(rating * 2) / 2;
  return (
    <p className="star-rating" aria-label={`Rated ${rating.toFixed(1)} out of 5 from ${count} review${plural(count)}`}>
      <span className="star-rating-stars" aria-hidden="true">
        {[1, 2, 3, 4, 5].map((i) => (
          <i key={i} className={`bi ${rounded >= i ? 'bi-star-fill' : rounded >= i - 0.5 ? 'bi-star-half' : 'bi-star'}`}></i>
        ))}
      </span>
      <span className="star-rating-text" aria-hidden="true">{`${rating.toFixed(1)} · ${count}`}</span>
    </p>
  );
}

/* One result card, as in patients/professional_search.html. */
function ProfessionalCard({ professional: p }) {
  const { t } = useT();
  // Each text is one string (one text node), as the template renders it,
  // so the browser lays the letters out exactly the same.
  const title = `${p.professional_title} · ${p.qualification}`;
  const practice = `${p.practice_type}${p.affiliations.length ? ` · ${p.affiliations.join(', ')}` : ''}`;
  const experience = `${p.years_of_experience} year${plural(p.years_of_experience)} experience`;
  return (
    <li>
      <article className="professional-card">
        <ProfessionalAvatar pictureUrl={p.profile_picture_url} initials={p.initials} />
        <div className="professional-card-body">
          <div className="professional-card-heading">
            <h2 className="professional-name" title={p.full_name}>{p.full_name}</h2>
            <span className="ed-status ed-status-success">{t('Verified')}</span>
          </div>
          <p className="professional-title" title={title}>{title}</p>
          <StarRating rating={p.rating ?? null} count={p.review_count ?? 0} />
          <ul className="professional-facts">
            <li><i className="bi bi-briefcase" aria-hidden="true"></i><span>{experience}</span></li>
            <li><i className="bi bi-geo-alt" aria-hidden="true"></i><span title={p.district}>{p.district}</span></li>
            <li><i className="bi bi-hospital" aria-hidden="true"></i><span title={practice}>{practice}</span></li>
            {p.next_slot && (
              <li className="professional-next-slot"><i className="bi bi-calendar2-check" aria-hidden="true"></i><span>{`${t('Next slot')} ${p.next_slot.date}, ${p.next_slot.start_time}`}</span></li>
            )}
          </ul>
          <a className="btn btn-ed-primary btn-sm professional-card-link" href={`/patient/professionals/${p.id}/`}>
            View profile<span className="visually-hidden">{` of ${p.full_name}`}</span>
          </a>
        </div>
      </article>
    </li>
  );
}

function Pagination({ page, search }) {
  const { t } = useT();
  if (page.num_pages <= 1) return null;
  // {% querystring page=N %}: the current query with only the page changed.
  const pageLink = (number) => {
    const params = new URLSearchParams(search);
    params.set('page', number);
    return `?${params}`;
  };
  return (
    <nav aria-label="Results pages">
      <ul className="pagination justify-content-center mt-4">
        {page.previous_page_number && <li className="page-item"><Link className="page-link" to={pageLink(page.previous_page_number)}>{t('Previous')}</Link></li>}
        <li className="page-item disabled"><span className="page-link">{`Page ${page.number} of ${page.num_pages}`}</span></li>
        {page.next_page_number && <li className="page-item"><Link className="page-link" to={pageLink(page.next_page_number)}>{t('Next')}</Link></li>}
      </ul>
    </nav>
  );
}

/* "25 verified professionals" (and "Clear all" when filtered), in the toolbar. */
function ResultsCount({ data }) {
  const { t } = useT();
  const { page, filters_applied: filtersApplied } = data;
  if (page === null) return <p className="results-count mb-0" role="status">{t('Check your filters')}</p>;
  const count = page.count;
  return (
    <p className="results-count mb-0" role="status">
      <span>{`${count} verified professional${plural(count)}${filtersApplied ? ` match${count === 1 ? 'es' : ''} your filters` : ''}`}</span>
      {filtersApplied && <AppLink className="results-clear" href={PAGE_URL}>{t('Clear all')}</AppLink>}
    </p>
  );
}

function Results({ data, search }) {
  const { t } = useT();
  const { page, filters_applied: filtersApplied } = data;
  if (page === null) {
    return <div className="alert alert-warning" role="alert">Please correct the highlighted filters to see results.</div>;
  }
  return (
    <>
      {page.results.length ? (
        <ul className="professional-grid">
          {page.results.map((professional) => <ProfessionalCard key={professional.id} professional={professional} />)}
        </ul>
      ) : (
        <div className="empty-state">
          <i className="bi bi-person-heart" aria-hidden="true"></i>
          {filtersApplied ? (
            <>
              <h2 className="empty-state-title">{t('No professionals match your search')}</h2>
              <p>No verified professionals match these filters. Try a different name, or remove a filter to see more.</p>
              <AppLink className="btn btn-ed-outline btn-sm" href={PAGE_URL}>{t('Clear all filters')}</AppLink>
            </>
          ) : (
            <>
              <h2 className="empty-state-title">{t('No professionals available yet')}</h2>
              <p className="mb-0">Verified professionals will appear here as they join EasyDoctor. Please check back soon.</p>
            </>
          )}
        </div>
      )}
      <Pagination page={page} search={search} />
    </>
  );
}

/*
 * /patient/professionals/: a compact name search with a Filters (funnel)
 * button; the other filters are in a collapsible panel (Bootstrap collapse),
 * closed unless one of them has an error. The URL query string is the same
 * as the old page's, so links and bookmarks keep working.
 */
/*
 * The search form. It is only drawn once the first results have loaded, so
 * its own hooks attach Bootstrap's collapse to the panel element that exists.
 */
function SearchForm({ data, onSearch, onClose }) {
  const { t } = useT();
  const { form } = data;
  const { fields } = form;
  const [values, setValues] = useState(() => initialValues(form));
  const [panelOpen, setPanelOpen] = useState(data.filters_open);
  const panel = useRef(null);
  useCollapse(panel, useCallback((open) => setPanelOpen(open), []));

  // New results are like a new page load: the submitted values (as Django
  // cleaned them) are shown, and the panel is open only when one of its
  // filters has an error.
  useEffect(() => {
    setValues(initialValues(data.form));
    setPanelOpen(data.filters_open);
  }, [data]);

  // Opened with the Search button: start typing straight away.
  const formRef = useRef(null);
  useEffect(() => {
    formRef.current?.querySelector(`#${CSS.escape(fields.q.id_for_label)}`)?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const onChange = (name, value) => setValues((current) => ({ ...current, [name]: value }));
  const onSubmit = (event) => {
    event.preventDefault();
    onSearch(toQuery(values));
  };

  return (
    <form className="search-bar search-pop" method="get" role="search" aria-label="Search professionals" id="professionalSearch"
          onSubmit={onSubmit} ref={formRef} onKeyDown={(event) => { if (event.key === 'Escape') onClose(); }}>
      <FormErrors errors={form.non_field_errors} />
      <div className="search-row">
        <div className="search-name">
          <label className="visually-hidden" htmlFor={fields.q.id_for_label}>{fields.q.label}</label>
          <i className="bi bi-search search-name-icon" aria-hidden="true"></i>
          <Widget field={fields.q} value={values.q} onChange={onChange} />
        </div>
        <button type="submit" className="btn btn-ed-primary search-submit">
          <i className="bi bi-search d-sm-none" aria-hidden="true"></i><span className="d-none d-sm-inline">{t('Search')}</span><span className="visually-hidden d-sm-none">{t('Search')}</span>
        </button>
        <button type="button" className="filter-toggle" data-bs-toggle="collapse" data-bs-target="#filterPanel"
                aria-controls="filterPanel" aria-expanded={panelOpen ? 'true' : 'false'}>
          <i className="bi bi-funnel" aria-hidden="true"></i>
          <span className="filter-toggle-label">{t('Filters')}</span>
          {data.active_filter_count > 0 && (
            <span className="filter-toggle-badge">{data.active_filter_count}<span className="visually-hidden"> active</span></span>
          )}
        </button>
        <button type="button" className="search-close" aria-label="Close search" onClick={onClose}>
          <i className="bi bi-x-lg" aria-hidden="true"></i>
        </button>
      </div>
      {fields.q.errors.length > 0 && (
        <div className="invalid-feedback d-block">
          {fields.q.errors.map((error) => <Fragment key={error}><i className="bi bi-exclamation-circle" aria-hidden="true"></i> {error}</Fragment>)}
        </div>
      )}

      <div className={`collapse ${panelOpen ? 'show' : ''}`} id="filterPanel" ref={panel}>
        <div className="ed-card filter-panel">
          <div className="filter-grid">
            <FormField field={fields.service} value={values.service} onChange={onChange} />
            <FormField field={fields.district} value={values.district} onChange={onChange} />
            <FormField field={fields.professional_title} value={values.professional_title} onChange={onChange} />
            <FormField field={fields.practice_type} value={values.practice_type} onChange={onChange} />
            <div className="ed-field" role="group" aria-labelledby="filterAvailabilityLabel">
              <span className="form-label" id="filterAvailabilityLabel">Availability</span>
              <div className="form-check filter-check">
                <Widget field={fields.available} value={values.available} onChange={onChange} />
                <label className="form-check-label" htmlFor={fields.available.id_for_label}>{fields.available.label}</label>
              </div>
            </div>
            <FormField field={fields.available_date} value={values.available_date} onChange={onChange} />
          </div>
          <div className="filter-actions">
            <AppLink className="btn btn-ed-outline" href={PAGE_URL}>Clear filters</AppLink>
            <button type="submit" className="btn btn-ed-primary"><i className="bi bi-check2" aria-hidden="true"></i> Apply filters</button>
          </div>
        </div>
      </div>
    </form>
  );
}

export default function ProfessionalSearchPage() {
  const { t } = useT();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [forbidden, setForbidden] = useState(false);
  // The search bar is closed until asked for, unless a search is in use.
  const [searchOpen, setSearchOpen] = useState(null);

  useEffect(() => {
    let current = true;
    api('/api/patient/professionals/', { params: searchParams })
      .then((result) => {
        if (!current) return;
        setData(result);
        setSearchOpen((open) => open ?? Boolean(result.form.fields.q.value || result.filters_applied || result.page === null));
        if (result.page === null) setSearchOpen(true); // show the filter errors
        window.scrollTo(0, 0); // a search was a page load, which starts at the top
      })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname + location.search), { replace: true });
        if (error.status === 403) setForbidden(true);
      });
    return () => { current = false; };
    // searchParams changes with location.search
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search]);

  if (forbidden) return <ForbiddenPage />;

  const closeSearch = () => {
    setSearchOpen(false);
    // Back to the Search button, which replaces the bar.
    requestAnimationFrame(() => document.querySelector('.search-open')?.focus());
  };

  return (
    <PatientLayout
      active="professionals"
      title="Find Professionals | EasyDoctor"
      pageTitle={t('Find Professionals')}
    >
      <h1 className="visually-hidden">Find a healthcare professional</h1>
      <div className="notice deposit-notice">
        <i className="bi bi-wallet2" aria-hidden="true"></i>
        <p className="mb-0"><strong>A deposit is required.</strong> You need to pay a deposit before booking a professional.</p>
      </div>
      {data && (
        <>
          <div className="search-toolbar">
            <ResultsCount data={data} />
            {!searchOpen && (
              <button type="button" className="btn btn-ed-primary search-open" aria-controls="professionalSearch"
                      aria-expanded="false" onClick={() => setSearchOpen(true)}>
                <i className="bi bi-search" aria-hidden="true"></i> {t('Search')}
                {data.active_filter_count > 0 && <span className="search-open-badge">{data.active_filter_count}<span className="visually-hidden"> filters active</span></span>}
              </button>
            )}
          </div>
          {searchOpen && (
            <SearchForm data={data} onSearch={(query) => navigate(`${PAGE_URL}?${query}`)} onClose={closeSearch} />
          )}
          <div className="search-results">
            <Results data={data} search={location.search} />
          </div>
        </>
      )}
    </PatientLayout>
  );
}
