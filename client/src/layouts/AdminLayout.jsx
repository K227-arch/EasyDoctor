import { useAuth } from '../auth/AuthContext.jsx';
import { useT } from '../i18n/TranslationContext.jsx';
import AppShell, { NavLink } from './AppShell.jsx';

/*
 * The administrator dashboard, as administration/_layout.html. Links are
 * hidden for sections this administrator cannot open (shell.sections);
 * every page and action is also checked on the server.
 * No administrator page is migrated yet (Phase 4); this layout is ready for them.
 */
export default function AdminLayout({ active, ...page }) {
  const { user, shell } = useAuth();
  const { t } = useT();
  const sections = shell.sections || {};
  const badges = shell.badges || {};
  const nav = (key, href, icon, label, badge, badgeLabel) => (
    <NavLink href={href} icon={icon} label={label} active={active === key} badge={badge} badgeLabel={badgeLabel} />
  );
  return (
    <AppShell
      {...page}
      sidebarLabel="Administrator dashboard"
      topbarButton={(
        <a className="app-icon-button" href="/admin/" aria-label="Open the Django admin site" title="Django admin">
          <i className="bi bi-gear" aria-hidden="true"></i>
        </a>
      )}
      sidebarNav={(
        <>
          <span className="app-nav-heading">{t('Administration')}</span>
          {nav('overview', '/administration/', 'bi-grid', t('Overview'))}
          {sections.users && nav('users', '/administration/users/', 'bi-people', t('Users'))}
          {sections.verification && nav('verification', '/administration/verification/', 'bi-patch-check', t('Verification'), badges.verification, 'awaiting')}
          {sections.hospitals && nav('hospitals', '/administration/hospitals/', 'bi-hospital', t('Hospitals'))}
          {sections.affiliations && nav('affiliations', '/administration/affiliations/', 'bi-diagram-3', t('Affiliations'))}
          {sections.services && nav('services', '/administration/services/', 'bi-heart-pulse', t('Services'))}
          {sections.appointments && nav('appointments', '/administration/appointments/', 'bi-calendar2-heart', t('Appointments'), badges.appointments, 'pending')}
          {sections.notifications && nav('notifications', '/administration/notifications/', 'bi-bell', t('Notifications'))}
          {nav('reports', '/administration/reports/', 'bi-bar-chart-line', t('Reports'))}
        </>
      )}
      accountLinks={(
        <>
          <li><span className="dropdown-item-text small text-muted-ed"><i className="bi bi-shield-check me-2" aria-hidden="true"></i>Administrator{user.is_superuser ? ' (superuser)' : ''}</span></li>
          <li><a className="dropdown-item" href="/admin/password_change/"><i className="bi bi-shield-lock me-2" aria-hidden="true"></i>{t('Change password')}</a></li>
          <li><a className="dropdown-item" href="/admin/"><i className="bi bi-gear me-2" aria-hidden="true"></i>Django admin</a></li>
        </>
      )}
    />
  );
}
