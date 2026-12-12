import { useAuth } from '../auth/AuthContext.jsx';
import AppShell, { NavLink } from './AppShell.jsx';

/*
 * The patient dashboard, as patients/_layout.html. `active` is the
 * sidebar item of the page (the old views' active_nav).
 */
export default function PatientLayout({ active, ...page }) {
  const { shell } = useAuth();
  const nav = (key, href, icon, label, badge, badgeLabel) => (
    <NavLink href={href} icon={icon} label={label} active={active === key} badge={badge} badgeLabel={badgeLabel} />
  );
  return (
    <AppShell
      {...page}
      sidebarLabel="Patient dashboard"
      notificationsUrl="/patient/notifications/"
      sidebarNav={(
        <>
          {nav('overview', '/patient/dashboard/', 'bi-grid', 'Overview')}
          {nav('services', '/patient/find-healthcare/', 'bi-heart-pulse', 'Find Healthcare')}
          {nav('professionals', '/patient/professionals/', 'bi-person-badge', 'Find Professionals')}
          {nav('appointments', '/patient/appointments/', 'bi-calendar2-heart', 'My Appointments')}
          {nav('notifications', '/patient/notifications/', 'bi-bell', 'Notifications', shell.unread_notifications, 'unread')}
          {nav('profile', '/patient/profile/', 'bi-person-circle', 'My Profile')}
        </>
      )}
      accountLinks={(
        <>
          <li><a className="dropdown-item" href="/patient/profile/"><i className="bi bi-person-circle me-2" aria-hidden="true"></i>My profile</a></li>
          <li><a className="dropdown-item" href="/patient/profile/password/"><i className="bi bi-shield-lock me-2" aria-hidden="true"></i>Change password</a></li>
        </>
      )}
    />
  );
}
