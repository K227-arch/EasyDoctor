import { useRef } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext.jsx';
import { LOGO_MARK } from '../assets/images/index.js';
import AppLink from '../components/AppLink.jsx';
import LanguagePicker from '../components/LanguagePicker.jsx';
import { InlineMessages } from '../components/Messages.jsx';
import LogoutForm from '../components/LogoutForm.jsx';
import { useDropdown, useOffcanvas } from '../hooks/bootstrap.js';
import { useT } from '../i18n/TranslationContext.jsx';
import BaseLayout from './BaseLayout.jsx';

/*
 * The dashboard shell shared by the patient, professional and administrator
 * dashboards, as partials/_app_shell.html: sidebar (an offcanvas below lg),
 * top bar with the bell and account menu, messages and the page header.
 *
 * Role layouts pass sidebarLabel, sidebarNav, notificationsUrl (or
 * topbarButton), accountAvatar (optional) and accountLinks. Pages pass
 * title, pageTitle, heading, intro, actions and children. A page without
 * a heading has no page header (it then provides its own <h1>).
 */
export default function AppShell({
  title, pageTitle, heading, intro = null, actions = null, children,
  sidebarLabel = 'Dashboard', sidebarNav, notificationsUrl, topbarButton = null, accountAvatar = null, accountLinks,
}) {
  const { user, shell } = useAuth();
  const { t } = useT();
  const location = useLocation();
  const sidebar = useRef(null);
  const accountToggle = useRef(null);
  useOffcanvas(sidebar, location.key);
  useDropdown(accountToggle);

  const unread = shell.unread_notifications;
  const initials = `${user.first_name.charAt(0)}${user.last_name.charAt(0)}`.toUpperCase();

  return (
    <BaseLayout title={title} bodyClass="app-body">
      <div className="app-shell">
        <aside className="app-sidebar offcanvas-lg offcanvas-start" tabIndex="-1" id="appSidebar"
               aria-labelledby="appSidebarLabel" ref={sidebar}>
          <div className="app-sidebar-header">
            <a className="brand brand-light" href="/" id="appSidebarLabel">
              <img src={LOGO_MARK} alt="" width="34" height="34" />
              <span>EasyDoctor</span>
            </a>
            <button type="button" className="btn-close btn-close-white d-lg-none" data-bs-dismiss="offcanvas"
                    data-bs-target="#appSidebar" aria-label={t('Close menu')}></button>
          </div>
          <nav className="app-nav" aria-label={sidebarLabel}>
            {sidebarNav}
          </nav>
          <div className="app-sidebar-footer">
            <a className="app-nav-link" href="/"><i className="bi bi-house" aria-hidden="true"></i> {t('EasyDoctor website')}</a>
            <LogoutForm>
              <button type="submit" className="app-nav-link"><i className="bi bi-box-arrow-right" aria-hidden="true"></i> {t('Log out')}</button>
            </LogoutForm>
          </div>
        </aside>

        <div className="app-main">
          <header className="app-topbar">
            <button className="app-menu-toggle d-lg-none" type="button" data-bs-toggle="offcanvas" data-bs-target="#appSidebar"
                    aria-controls="appSidebar" aria-label={t('Open menu')}>
              <i className="bi bi-list" aria-hidden="true"></i>
            </button>
            <div className="app-topbar-title">{pageTitle}</div>
            <div className="app-topbar-actions">
              {topbarButton || (
                <a className="app-icon-button" href={notificationsUrl}
                   aria-label={`${t('Notifications')}${unread ? `, ${unread} unread` : ''}`}>
                  <i className="bi bi-bell" aria-hidden="true"></i>
                  {unread ? <span className="app-icon-badge" aria-hidden="true">{unread}</span> : null}
                </a>
              )}
              <div className="dropdown">
                <button className="app-account" type="button" data-bs-toggle="dropdown" aria-expanded="false" ref={accountToggle}>
                  {accountAvatar || <span className="avatar avatar-sm" aria-hidden="true">{initials}</span>}
                  <span className="app-account-name d-none d-sm-inline">{user.first_name}</span>
                  <i className="bi bi-chevron-down" aria-hidden="true"></i>
                </button>
                <ul className="dropdown-menu dropdown-menu-end">
                  <li><span className="dropdown-item-text"><strong>{user.full_name}</strong><br /><small className="text-muted-ed">{user.email}</small></span></li>
                  <li><hr className="dropdown-divider" /></li>
                  <li><span className="dropdown-item-text"><LanguagePicker /></span></li>
                  <li><hr className="dropdown-divider" /></li>
                  {accountLinks}
                  <li><hr className="dropdown-divider" /></li>
                  <li>
                    <LogoutForm>
                      <button type="submit" className="dropdown-item"><i className="bi bi-box-arrow-right me-2" aria-hidden="true"></i>{t('Log out')}</button>
                    </LogoutForm>
                  </li>
                </ul>
              </div>
            </div>
          </header>

          <div className="app-content">
            <InlineMessages />
            {heading && (
              <div className="app-page-header">
                <div>
                  <h1 className="app-page-title">{heading}</h1>
                  {intro}
                </div>
                <div className="app-page-actions">{actions}</div>
              </div>
            )}
            {children}
          </div>
        </div>
      </div>
    </BaseLayout>
  );
}

/** A sidebar link (the app-nav-link pattern of the role layouts). */
export function NavLink({ href, icon, label, active, badge = 0, badgeLabel = '' }) {
  return (
    <AppLink className={`app-nav-link ${active ? 'active' : ''}`} href={href} aria-current={active ? 'page' : undefined}>
      <i className={`bi ${icon}`} aria-hidden="true"></i> {label}
      {badge ? <span className="app-nav-badge">{badge}<span className="visually-hidden"> {badgeLabel}</span></span> : null}
    </AppLink>
  );
}
