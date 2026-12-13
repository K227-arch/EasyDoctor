import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, ApiError, loginUrl } from '../../api/client.js';
import { useAuth } from '../../auth/AuthContext.jsx';
import AppLink from '../../components/AppLink.jsx';
import { useT } from '../../i18n/TranslationContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';

const APPOINTMENTS_URL = '/patient/appointments/';
const BOOK_URL = '/patient/find-healthcare/';

/* The badge colours of patients/_appointment_status.html. */
const STATUS_CLASS = {
  accepted: 'ed-status-success',
  pending: 'ed-status-warning',
  rejected: 'ed-status-danger',
  completed: 'ed-status-premium',
};

const STATS = [
  { key: 'upcoming', label: 'Upcoming', status: 'accepted' },
  { key: 'pending', label: 'Pending', status: 'pending' },
  { key: 'completed', label: 'Completed', status: 'completed' },
];

function BookButton({ small = false, className = '' }) {
  const { t } = useT();
  return (
    <AppLink className={`btn btn-ed-primary${small ? ' btn-sm' : ''} ${className}`.trim()} href={BOOK_URL}>
      <i className="bi bi-plus-lg" aria-hidden="true"></i> {t('Book a home visit')}
    </AppLink>
  );
}

/* One white card with the three counts, each opening My Appointments filtered by that status. */
function StatsStrip({ stats }) {
  const { t } = useT();
  return (
    <nav className="ed-card stats-strip" aria-label="Your visits">
      {STATS.map(({ key, label, status }) => (
        <AppLink key={key} className="stats-strip-item" href={`${APPOINTMENTS_URL}?status=${status}`}>
          <span className="stats-strip-value">{stats[key]}</span>
          <span className="stats-strip-label">{t(label)}</span>
        </AppLink>
      ))}
    </nav>
  );
}

/* A compact upcoming visit; the whole row opens the appointment in My Appointments. */
function VisitRow({ visit: v }) {
  const meta = `${v.professional} · ${v.when}, ${v.start_time}–${v.end_time} · ${v.location}`;
  return (
    <li>
      <AppLink className="visit-row" href={`${APPOINTMENTS_URL}?status=${v.status}#appointment-${v.id}`}>
        <span className="appointment-date visit-row-date" aria-hidden="true">
          <span className="appointment-day">{v.day}</span>
          <span className="appointment-month">{v.month}</span>
        </span>
        <span className="visit-row-body">
          <span className="visit-row-service">{v.service}</span>
          <span className="visit-row-meta" title={meta}>
            <time dateTime={`${v.date}T${v.start_time}`}>{meta}</time>
          </span>
        </span>
        <span className={`ed-status ${STATUS_CLASS[v.status] || ''}`}>{v.status_label}</span>
      </AppLink>
    </li>
  );
}

function UpcomingVisits({ visits }) {
  const { t } = useT();
  return (
    <section className="ed-card upcoming-visits" aria-labelledby="upcoming-visits-heading">
      <div className="card-heading">
        <h2 className="card-title-ed mb-0" id="upcoming-visits-heading">{t('Upcoming visits')}</h2>
        {visits.length > 0 && <AppLink className="small-link" href={APPOINTMENTS_URL}>{t('View all')}</AppLink>}
      </div>
      {visits.length ? (
        <ul className="visit-list">
          {visits.map((visit) => <VisitRow key={visit.id} visit={visit} />)}
        </ul>
      ) : (
        <div className="empty-inline">
          <i className="bi bi-calendar2" aria-hidden="true"></i>
          <p className="mb-3">{t('No upcoming visits')}</p>
          <BookButton small />
        </div>
      )}
    </section>
  );
}

/*
 * /patient/dashboard/: welcome header with the one booking button, a slim
 * row of visit counts, and the next visits. Data from /api/patient/dashboard/,
 * the same counts and visits as the old Django page.
 */
export default function PatientDashboardPage() {
  const { t } = useT();
  const { user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [forbidden, setForbidden] = useState(false);

  useEffect(() => {
    let current = true;
    api('/api/patient/dashboard/')
      .then((result) => { if (current) setData(result); })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname), { replace: true });
        if (error.status === 403) setForbidden(true);
      });
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.key]);

  if (forbidden) return <ForbiddenPage />;

  return (
    <PatientLayout
      active="overview"
      title="Overview | EasyDoctor"
      pageTitle={t('Overview')}
      heading={`${t('Welcome')}, ${user.first_name}`}
      intro={<p className="app-page-intro">{t('Your home visits at a glance.')}</p>}
      actions={<BookButton className="overview-book" />}
    >
      {data && (
        <div className="patient-overview">
          {!data.has_profile && (
            <div className="notice">
              <i className="bi bi-info-circle" aria-hidden="true"></i>
              <p className="mb-0">{t('Please complete your profile with your district before requesting appointments.')}</p>
            </div>
          )}
          <StatsStrip stats={data.stats} />
          <UpcomingVisits visits={data.next_visits} />
        </div>
      )}
    </PatientLayout>
  );
}
