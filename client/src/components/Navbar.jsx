import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext.jsx';
import { hideCollapse, useCollapse } from '../hooks/bootstrap.js';
import { useT } from '../i18n/TranslationContext.jsx';
import { LOGO_MARK } from '../assets/images/index.js';
import AppLink from './AppLink.jsx';
import LogoutForm from './LogoutForm.jsx';

/* The home page sections linked from the header. */
const SECTIONS = [
  { id: 'top', label: 'Home' },
  { id: 'about', label: 'About' },
  { id: 'services', label: 'Services' },
  { id: 'how-it-works', label: 'How It Works' },
];

/* On the home page, the id of the section in view (main.js initActiveSectionLinks). */
function useActiveSection(enabled) {
  const [active, setActive] = useState(null);
  useEffect(() => {
    setActive(null);
    if (!enabled || typeof IntersectionObserver === 'undefined') return undefined;
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => { if (entry.isIntersecting) setActive(entry.target.id); });
    }, { rootMargin: '-45% 0px -50% 0px' });
    SECTIONS.forEach(({ id }) => {
      const section = document.getElementById(id);
      if (section) observer.observe(section);
    });
    return () => observer.disconnect();
  }, [enabled]);
  return active;
}

/*
 * The public site header, as partials/_navbar.html, with the main.js
 * behaviours it needs: a shadow once the page scrolls (initHeaderShadow),
 * closing the mobile menu after a link is chosen (initMobileNavClose) and
 * the home page's section highlighting. `floating`: a rounded translucent bar
 * over the top of the home page's photo hero.
 */
export default function Navbar({ floating = false }) {
  const { authenticated, user } = useAuth();
  const { t } = useT();
  const { pathname } = useLocation();
  const activeSection = useActiveSection(pathname === '/');
  const [scrolled, setScrolled] = useState(false);
  const menu = useRef(null);
  useCollapse(menu);

  useEffect(() => {
    const update = () => setScrolled(window.scrollY > 8);
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, []);

  const closeMenuOnLink = (event) => {
    if (event.target.closest('a') && menu.current.classList.contains('show')) hideCollapse(menu.current);
  };

  return (
    <header className={`site-header sticky-top${floating ? ' site-header--floating' : ''}${scrolled ? ' is-scrolled' : ''}`}>
      <nav className="navbar navbar-expand-lg" aria-label="Main navigation">
        <div className="container">
          <a className="navbar-brand brand" href="/">
            <img src={LOGO_MARK} alt="" width="36" height="36" />
            <span>Easy<span className="brand-accent">Doctor</span></span>
          </a>

          <button className="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#mainNav"
                  aria-controls="mainNav" aria-expanded="false" aria-label="Toggle navigation">
            <i className="bi bi-list" aria-hidden="true"></i>
          </button>

          <div className="collapse navbar-collapse" id="mainNav" ref={menu} onClick={closeMenuOnLink}>
            <ul className="navbar-nav mx-lg-auto gap-lg-1">
              {SECTIONS.map(({ id, label }) => (
                <li className="nav-item" key={id}>
                  <a className={`nav-link${activeSection === id ? ' active' : ''}`} href={`/#${id}`} data-section={id}
                     aria-current={activeSection === id ? 'location' : undefined}>{t(label)}</a>
                </li>
              ))}
            </ul>
            <div className="navbar-actions">
              {authenticated ? (
                <>
                  {user.is_staff && <a className="nav-link" href="/admin/">{t('Admin')}</a>}
                  <LogoutForm className="logout-form">
                    <button type="submit" className="nav-link">{t('Log out')}</button>
                  </LogoutForm>
                  <a className="btn btn-ed-primary" href="/accounts/dashboard/">{t('My dashboard')}</a>
                </>
              ) : (
                <>
                  <AppLink className="nav-link" href="/accounts/login/">{t('Login')}</AppLink>
                  <a className="btn btn-ed-primary" href="/accounts/register/">{t('Get Started')}</a>
                </>
              )}
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
}
