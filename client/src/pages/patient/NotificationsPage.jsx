import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { api, ApiError, getCookie, loginUrl } from '../../api/client.js';
import { useAuth } from '../../auth/AuthContext.jsx';
import PatientLayout from '../../layouts/PatientLayout.jsx';
import ForbiddenPage from '../ForbiddenPage.jsx';

const PAGE_URL = '/patient/notifications/';

/* Short title and icon for each notification type (the stored title stays as it is). */
const TYPES = {
  appointment_submitted: { title: 'Request sent', icon: 'bi-send', tone: 'navy' },
  new_appointment_request: { title: 'New request', icon: 'bi-send', tone: 'navy' },
  appointment_accepted: { title: 'Visit accepted', icon: 'bi-check-circle', tone: 'success' },
  appointment_completed: { title: 'Visit completed', icon: 'bi-check-circle', tone: 'success' },
  appointment_rejected: { title: 'Request declined', icon: 'bi-x-circle', tone: 'danger' },
  cancelled_by_professional: { title: 'Cancelled by professional', icon: 'bi-x-circle', tone: 'danger' },
  cancelled_by_patient: { title: 'Cancelled by patient', icon: 'bi-x-circle', tone: 'danger' },
  cancelled_by_administrator: { title: 'Cancelled by EasyDoctor', icon: 'bi-x-circle', tone: 'danger' },
  appointment_reminder: { title: 'Upcoming visit', icon: 'bi-alarm', tone: 'warning' },
  booking_fee_received: { title: 'Booking fee received', icon: 'bi-receipt', tone: 'success' },
  payment_needs_attention: { title: 'Payment needs attention', icon: 'bi-exclamation-triangle', tone: 'danger' },
  new_message: { title: 'New message', icon: 'bi-chat-dots', tone: 'navy' },
};
const FALLBACK_TYPE = { icon: 'bi-bell', tone: 'navy' };

/*
 * The page's existing Django POST endpoints (mark one / mark all as read),
 * with the CSRF token as a header. They answer with a redirect, which is
 * not followed: only the change matters here.
 */
async function postToPage(url, fields = {}) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'X-CSRFToken': getCookie('csrftoken'), 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams(fields),
    credentials: 'same-origin',
    redirect: 'manual',
    keepalive: true, // finishes even when the row then opens another page
  });
  if (!response.ok && response.type !== 'opaqueredirect') throw new Error(`Request failed (${response.status})`);
}

const MONTH_DAY = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });
const MONTH_DAY_YEAR = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
const FULL = new Intl.DateTimeFormat('en-GB', { dateStyle: 'full', timeStyle: 'short' });

function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

const DAY_MS = 24 * 60 * 60 * 1000;

/* "Today", "Yesterday" or "Earlier", in the visitor's own time zone. */
function dayGroup(date, now) {
  const days = Math.round((startOfDay(now) - startOfDay(date)) / DAY_MS);
  if (days <= 0) return 'Today';
  if (days === 1) return 'Yesterday';
  return 'Earlier';
}

/* "Just now", "12m ago", "3h ago", "Yesterday", "5 Dec" (with the year when it is not this year). */
function relativeTime(date, now) {
  const minutes = Math.floor((now - date) / 60000);
  const group = dayGroup(date, now);
  if (group === 'Today') {
    if (minutes < 1) return 'Just now';
    if (minutes < 60) return `${minutes}m ago`;
    return `${Math.floor(minutes / 60)}h ago`;
  }
  if (group === 'Yesterday') return 'Yesterday';
  return (date.getFullYear() === now.getFullYear() ? MONTH_DAY : MONTH_DAY_YEAR).format(date);
}

/* professional · service · date and time; without an appointment, the message itself. */
function summary(notification) {
  const a = notification.appointment;
  if (a) return `${a.professional} · ${a.service} · ${a.when}`;
  return notification.message.replace(/\s*\(Kampala time\)/g, '');
}

/* Where a row leads: the chat for a message, otherwise the appointment in My Appointments. */
function appointmentUrl(notification) {
  const a = notification.appointment;
  if (a && notification.type === 'new_message') return `/patient/appointments/${a.id}/chat/`;
  return a ? `/patient/appointments/?status=${a.status}#appointment-${a.id}` : null;
}

function NotificationRow({ notification: n, now, onOpen }) {
  const type = TYPES[n.type] || { ...FALLBACK_TYPE, title: n.title };
  const created = new Date(n.created_at);
  const href = appointmentUrl(n);
  const content = (
    <>
      <span className={`notif-icon notif-icon-${type.tone}`} aria-hidden="true"><i className={`bi ${type.icon}`}></i></span>
      <span className="notif-main">
        <span className="notif-title">
          {!n.is_read && <span className="visually-hidden">Unread: </span>}{type.title}
        </span>
        <span className="notif-summary">{summary(n)}</span>
      </span>
      <span className="notif-meta">
        <time className="notif-time" dateTime={n.created_at} title={FULL.format(created)}>{relativeTime(created, now)}</time>
        {!n.is_read && <span className="notif-dot" aria-hidden="true"></span>}
      </span>
    </>
  );
  const className = `notif-row${n.is_read ? '' : ' is-unread'}`;
  // The full message as a tooltip; a click marks it read and opens the appointment.
  return (
    <li>
      {href ? (
        <a className={className} href={href} title={n.message} onClick={(event) => { event.preventDefault(); onOpen(n, href); }}>
          {content}
        </a>
      ) : (
        <button type="button" className={className} title={n.message} onClick={() => onOpen(n, null)}>
          {content}
        </button>
      )}
    </li>
  );
}

function CaughtUp() {
  return (
    <div className="empty-state">
      <i className="bi bi-bell" aria-hidden="true"></i>
      <h2 className="empty-state-title mb-0">You&apos;re all caught up</h2>
    </div>
  );
}

function Pagination({ page, search }) {
  if (page.num_pages <= 1) return null;
  const pageLink = (number) => {
    const params = new URLSearchParams(search);
    params.set('page', number);
    return `?${params}`;
  };
  return (
    <nav aria-label="Notification pages">
      <ul className="pagination justify-content-center mt-4">
        {page.previous_page_number && <li className="page-item"><Link className="page-link" to={pageLink(page.previous_page_number)}>Newer</Link></li>}
        <li className="page-item disabled"><span className="page-link">{`Page ${page.number} of ${page.num_pages}`}</span></li>
        {page.next_page_number && <li className="page-item"><Link className="page-link" to={pageLink(page.next_page_number)}>Older</Link></li>}
      </ul>
    </nav>
  );
}

/*
 * /patient/notifications/: a toolbar (All / Unread, Mark all as read) and one
 * card listing the notifications by day. Data from /api/patient/notifications/
 * (same query string and pages as the old page); marking as read uses the
 * old page's POST endpoints.
 */
export default function NotificationsPage() {
  const { refresh } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [forbidden, setForbidden] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let current = true;
    api('/api/patient/notifications/', { params: searchParams })
      .then((result) => { if (current) setData(result); })
      .catch((error) => {
        if (!current || !(error instanceof ApiError)) return;
        if (error.status === 401) navigate(loginUrl(location.pathname + location.search), { replace: true });
        if (error.status === 403) setForbidden(true);
      });
    return () => { current = false; };
    // searchParams changes with location.search
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.search, reload]);

  if (forbidden) return <ForbiddenPage />;

  const showUnread = data ? data.show_unread : searchParams.get('show') === 'unread';
  const show = showUnread ? 'unread' : '';

  const open = async (notification, href) => {
    if (!notification.is_read) {
      try {
        await postToPage(`/patient/notifications/${notification.id}/read/`, { show });
      } catch {
        // Opening the appointment matters more than the read mark.
      }
    }
    if (href) {
      window.location.assign(href);
      return;
    }
    setReload((n) => n + 1);
    refresh(); // the sidebar and bell counts
  };

  const markAllRead = async () => {
    try {
      await postToPage('/patient/notifications/read-all/', { show });
    } finally {
      setReload((n) => n + 1);
      refresh(); // counts, and the "marked as read" message
    }
  };

  const now = new Date();
  const groups = [];
  if (data) {
    for (const notification of data.page.results) {
      const label = dayGroup(new Date(notification.created_at), now);
      const last = groups[groups.length - 1];
      if (last && last.label === label) last.items.push(notification);
      else groups.push({ label, items: [notification] });
    }
  }

  return (
    <PatientLayout active="notifications" title="Notifications | EasyDoctor" pageTitle="Notifications">
      <h1 className="visually-hidden">Notifications</h1>
      {data && (
        <>
          <div className="notif-toolbar">
            <nav className="segmented" aria-label="Filter notifications">
              <Link className={`segmented-item${showUnread ? '' : ' active'}`} to={PAGE_URL} aria-current={showUnread ? undefined : 'page'}>All</Link>
              <Link className={`segmented-item${showUnread ? ' active' : ''}`} to={`${PAGE_URL}?show=unread`} aria-current={showUnread ? 'page' : undefined}>
                Unread <span className="segmented-count">{data.unread_count}</span>
              </Link>
            </nav>
            {data.unread_count > 0 && (
              <button type="button" className="btn btn-link btn-sm notif-mark-all" onClick={markAllRead}>
                <i className="bi bi-check2-all" aria-hidden="true"></i> Mark all as read
              </button>
            )}
          </div>

          {data.page.results.length ? (
            <div className="ed-card notif-card">
              {groups.map((group) => (
                <section key={group.label} className="notif-group" aria-label={group.label}>
                  <h2 className="notif-group-heading">{group.label}</h2>
                  <ul className="notif-list">
                    {group.items.map((n) => <NotificationRow key={n.id} notification={n} now={now} onOpen={open} />)}
                  </ul>
                </section>
              ))}
            </div>
          ) : <CaughtUp />}

          <Pagination page={data.page} search={location.search} />
        </>
      )}
    </PatientLayout>
  );
}
