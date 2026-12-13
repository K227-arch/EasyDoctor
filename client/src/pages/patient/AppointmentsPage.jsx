import { useEffect, useState } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { api, ApiError, loginUrl, postToPage } from '../../api/client.js';
import { useAuth } from '../../auth/AuthContext.jsx';
import AppLink from '../../components/AppLink.jsx';
import Reveal from '../../components/Reveal.jsx';
import { useT } from '../../i18n/TranslationContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';

const PAGE_URL = '/patient/appointments/';
const FIND_URL = '/patient/professionals/';

const STATUS_CLASS = {
  accepted: 'ed-status-success',
  pending: 'ed-status-warning',
  rejected: 'ed-status-danger',
  completed: 'ed-status-premium',
};

/*
 * The steps of an appointment's life, from its status:
 *   Requested -> Accepted -> Completed
 *             -> Declined            (a pending request can be declined)
 *                         -> Cancelled (an accepted visit can be cancelled)
 * A pending request cancelled by the patient ends at its second step.
 * state: done, current, todo or stopped (declined or cancelled).
 */
function lifecycle(a) {
  const requested = { label: 'Requested', detail: a.requested_on, state: 'done' };
  const visit = { label: 'Visit', detail: a.visit_on, state: 'todo' };
  switch (a.status) {
    case 'pending':
      return [requested, { label: 'Awaiting reply', state: 'current' }, visit];
    case 'accepted':
      return [requested, { label: 'Accepted', state: 'done' }, { ...visit, state: 'current' }];
    case 'completed':
      return [requested, { label: 'Accepted', state: 'done' }, { label: 'Completed', detail: visit.detail, state: 'done' }];
    case 'rejected':
      return [requested, { label: 'Declined', state: 'stopped' }];
    case 'cancelled':
      return a.was_accepted
        ? [requested, { label: 'Accepted', state: 'done' }, { label: 'Cancelled', detail: a.cancelled_on, state: 'stopped' }]
        : [requested, { label: 'Cancelled', detail: a.cancelled_on, state: 'stopped' }];
    default:
      return [requested];
  }
}

const STEP_ICON = { done: 'bi-check-lg', stopped: 'bi-x-lg' };

function Lifecycle({ appointment }) {
  const { t } = useT();
  const steps = lifecycle(appointment);
  return (
    <ol className="lifecycle" aria-label="Appointment progress">
      {steps.map((step, index) => (
        <li key={step.label} className={`lifecycle-step is-${step.state}`}
            aria-current={step.state === 'current' ? 'step' : undefined}>
          <span className="lifecycle-dot" aria-hidden="true">
            {STEP_ICON[step.state] && <i className={`bi ${STEP_ICON[step.state]}`}></i>}
          </span>
          <span className="lifecycle-label">
            {t(step.label)}
            {step.detail && <span className="lifecycle-detail">{step.detail}</span>}
          </span>
          {index < steps.length - 1 && <span className="lifecycle-line" aria-hidden="true"></span>}
        </li>
      ))}
    </ol>
  );
}

/* The cancel form, opened inside the card (reason optional, as before). */
function CancelForm({ appointment, onCancelled, onClose }) {
  const { t } = useT();
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const fieldId = `reason-${appointment.id}`;
  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      await postToPage(`/patient/appointments/${appointment.id}/cancel/`, { reason, next: PAGE_URL });
    } finally {
      setBusy(false);
      onCancelled();
    }
  };
  return (
    <form className="appt-cancel" onSubmit={submit}>
      <p className="appt-cancel-title">{t('Cancel this appointment?')}</p>
      <label className="form-label" htmlFor={fieldId}>{t('Reason')} <span className="text-muted-ed fw-normal">{t('(optional)')}</span></label>
      <textarea className="form-control" id={fieldId} rows="2" maxLength={1000} value={reason}
                onChange={(event) => setReason(event.target.value)} autoFocus />
      <div className="appt-cancel-actions">
        <button type="button" className="btn btn-ed-outline btn-sm" onClick={onClose}>{t('Keep appointment')}</button>
        <button type="submit" className="btn btn-danger btn-sm" disabled={busy}>{t('Cancel appointment')}</button>
      </div>
    </form>
  );
}

function AppointmentCard({ appointment: a, highlighted, onChanged }) {
  const { t } = useT();
  const [cancelling, setCancelling] = useState(false);
  return (
    <article className={`ed-card appt-card${highlighted ? ' is-highlighted' : ''}`} id={`appointment-${a.id}`}>
      <div className="appt-card-head">
        <div className="appointment-date" aria-hidden="true">
          <span className="appointment-day">{a.day}</span>
          <span className="appointment-month">{a.month}</span>
        </div>
        <div className="appt-card-main">
          <div className="appointment-heading">
            <h2 className="appointment-service">{a.service}</h2>
            <span className={`ed-status ${STATUS_CLASS[a.status] || ''}`}>{a.status_label}</span>
          </div>
          <ul className="appointment-meta">
            <li><i className="bi bi-person" aria-hidden="true"></i>{`${a.professional}, ${a.professional_title}`}</li>
            <li><i className="bi bi-clock" aria-hidden="true"></i><time dateTime={`${a.date}T${a.start_time}`}>{a.when}</time></li>
            <li><i className="bi bi-geo-alt" aria-hidden="true"></i>{a.location}</li>
            {a.booking_payment && (
              <li><i className="bi bi-receipt" aria-hidden="true"></i>{`Booking fee paid: UGX ${Number(a.booking_payment.amount).toLocaleString('en-US')} on ${a.booking_payment.paid_on} (non-refundable), reference ${a.booking_payment.reference}`}</li>
            )}
          </ul>
          {a.chat && (
            <div className="appointment-chat">
              <AppLink className="btn btn-ed-outline btn-sm chat-link" href={a.chat.url}>
                <i className="bi bi-chat-dots" aria-hidden="true"></i> Messages
                {a.chat.unread > 0 && <> <span className="chat-link-badge">{a.chat.unread}<span className="visually-hidden"> unread</span></span></>}
              </AppLink>
            </div>
          )}
        </div>
      </div>

      <Lifecycle appointment={a} />

      {a.status === 'cancelled' && (
        <p className="appointment-note">
          {`Cancelled by ${a.cancelled_by}${a.cancelled_on ? ` on ${a.cancelled_on}` : ''}.`}
          {a.cancellation_reason && ` Reason: ${a.cancellation_reason}`}
        </p>
      )}

      {a.is_active && (cancelling ? (
        <CancelForm appointment={a} onClose={() => setCancelling(false)} onCancelled={() => { setCancelling(false); onChanged(); }} />
      ) : (
        <div className="appointment-actions">
          <button type="button" className="btn btn-outline-secondary btn-sm" onClick={() => setCancelling(true)}>{t('Cancel appointment')}</button>
        </div>
      ))}
    </article>
  );
}

/*
 * /patient/appointments/: each appointment as a card with its lifecycle
 * progress (no status tabs). ?status= still filters, as the old page, for
 * the dashboard's links. Data from /api/patient/appointments/; cancelling
 * uses the old page's POST endpoint.
 */
export default function AppointmentsPage() {
  const { t } = useT();
  const { refresh } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [forbidden, setForbidden] = useState(false);
  const [reload, setReload] = useState(0);
  const highlightId = location.hash.startsWith('#appointment-') ? location.hash.slice('#appointment-'.length) : null;

  useEffect(() => {
    let current = true;
    api('/api/patient/appointments/', { params: searchParams })
      .then((result) => { if (current) setData(result); })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname + location.search), { replace: true });
        if (error.status === 403) setForbidden(true);
      });
    return () => { current = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search, reload]);

  // Opened from the dashboard or a notification: go to that appointment.
  useEffect(() => {
    if (!data || !highlightId) return;
    document.getElementById(`appointment-${highlightId}`)?.scrollIntoView({ block: 'center' });
  }, [data, highlightId]);

  if (forbidden) return <ForbiddenPage />;

  const changed = () => {
    setReload((n) => n + 1);
    refresh(); // counts, and the "cancelled" message
  };

  return (
    <PatientLayout
      active="appointments"
      title="My Appointments | EasyDoctor"
      pageTitle={t('My Appointments')}
      heading={t('My appointments')}
      intro={<p className="app-page-intro">{t('Your home visit requests and where each one is.')}</p>}
      actions={<AppLink className="btn btn-ed-primary" href={FIND_URL}><i className="bi bi-plus-lg" aria-hidden="true"></i> {t('New request')}</AppLink>}
    >
      {data && data.needs_profile && (
        <div className="notice">
          <i className="bi bi-info-circle" aria-hidden="true"></i>
          <p className="mb-0">{t('Please complete your profile before managing appointments.')}</p>
        </div>
      )}
      {data && !data.needs_profile && (
        <>
          {data.status && (
            <p className="appt-filter">
              <span>{`${t('Showing')} ${data.status} ${t('appointments.')}`}</span>
              <AppLink className="small-link" href={PAGE_URL}>{t('Show all')}</AppLink>
            </p>
          )}
          {data.appointments.length ? (
            <div className="appt-list">
              {data.appointments.map((a, index) => (
                <Reveal key={a.id} delay={Math.min(index, 3) * 60}>
                  <AppointmentCard appointment={a} highlighted={String(a.id) === highlightId} onChanged={changed} />
                </Reveal>
              ))}
            </div>
          ) : (
            <div className="empty-state">
              <i className="bi bi-calendar2" aria-hidden="true"></i>
              <p className="mb-3">{data.status ? `${t('You have no')} ${data.status} ${t('appointments.')}` : t('You have not requested any appointments yet.')}</p>
              <AppLink className="btn btn-ed-primary btn-sm" href={FIND_URL}>Find a professional</AppLink>
            </div>
          )}
        </>
      )}
    </PatientLayout>
  );
}
