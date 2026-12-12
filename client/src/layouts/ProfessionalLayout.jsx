import { useAuth } from '../auth/AuthContext.jsx';
import ProfessionalAvatar from '../components/ProfessionalAvatar.jsx';
import AppShell, { NavLink } from './AppShell.jsx';

/*
 * The healthcare professional dashboard, as professionals/_layout.html.
 * No professional page is migrated yet (Phase 3); this layout is ready for them.
 */
export default function ProfessionalLayout({ active, ...page }) {
  const { user, shell } = useAuth();
  const nav = (key, href, icon, label, badge, badgeLabel) => (
    <NavLink href={href} icon={icon} label={label} active={active === key} badge={badge} badgeLabel={badgeLabel} />
  );
  const initials = `${user.first_name.charAt(0)}${user.last_name.charAt(0)}`.toUpperCase();
  return (
    <AppShell
      {...page}
      sidebarLabel="Professional dashboard"
      notificationsUrl="/professional/notifications/"
      accountAvatar={<ProfessionalAvatar pictureUrl={shell.profile_picture_url} initials={initials} size="sm" />}
      sidebarNav={(
        <>
          {nav('overview', '/professional/dashboard/', 'bi-grid', 'Overview')}
          {nav('appointments', '/professional/appointments/', 'bi-calendar2-heart', 'Appointments', shell.pending_requests, 'pending')}
          {nav('availability', '/professional/availability/', 'bi-clock', 'My Availability')}
          {nav('services', '/professional/services/', 'bi-heart-pulse', 'My Services')}
          {nav('notifications', '/professional/notifications/', 'bi-bell', 'Notifications', shell.unread_notifications, 'unread')}
          {nav('profile', '/professional/profile/', 'bi-person-badge', 'My Profile')}
          {nav('affiliations', '/professional/affiliations/', 'bi-hospital', 'Hospital Affiliations')}
        </>
      )}
      accountLinks={(
        <>
          <li><a className="dropdown-item" href="/professional/profile/"><i className="bi bi-person-badge me-2" aria-hidden="true"></i>My profile</a></li>
          <li><a className="dropdown-item" href="/professional/profile/password/"><i className="bi bi-shield-lock me-2" aria-hidden="true"></i>Change password</a></li>
        </>
      )}
    />
  );
}
