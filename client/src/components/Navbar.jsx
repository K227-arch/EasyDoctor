import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../auth/AuthContext.jsx';
import { hideCollapse, useCollapse } from '../hooks/bootstrap.js';
import AppLink from './AppLink.jsx';
import LogoutForm from './LogoutForm.jsx';

/*
 * The public site header, as partials/_navbar.html, with the main.js
 * behaviours it needs: a shadow once the page scrolls (initHeaderShadow)
 * and closing the mobile menu after a link is chosen (initMobileNavClose).
 * The landing page's section highlighting stays with the Django home page.
 */
export default function Navbar() {
  const { authenticated, user } = useAuth();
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
    <header className={`site-header sticky-top${scrolled ? ' is-scrolled' : ''}`}>
      <nav className="navbar navbar-expand-lg" aria-label="Main navigation">
        <div className="container">
          <a className="navbar-brand brand" href="/">
            <img src="/static/images/logo-mark.svg" alt="" width="36" height="36" />
            <span>Easy<span className="brand-accent">Doctor</span></span>
          </a>

          <button className="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#mainNav"
                  aria-controls="mainNav" aria-expanded="false" aria-label="Toggle navigation">
            <i className="bi bi-list" aria-hidden="true"></i>
          </button>

          <div className="collapse navbar-collapse" id="mainNav" ref={menu} onClick={closeMenuOnLink}>
            <ul className="navbar-nav mx-lg-auto gap-lg-1">
              <li className="nav-item"><a className="nav-link" href="/#top" data-section="top">Home</a></li>
              <li className="nav-item"><a className="nav-link" href="/#about" data-section="about">About</a></li>
              <li className="nav-item"><a className="nav-link" href="/#services" data-section="services">Services</a></li>
              <li className="nav-item"><a className="nav-link" href="/#how-it-works" data-section="how-it-works">How It Works</a></li>
            </ul>
            <div className="navbar-actions">
              {authenticated ? (
                <>
                  {user.is_staff && <a className="nav-link" href="/admin/">Admin</a>}
                  <LogoutForm className="logout-form">
                    <button type="submit" className="nav-link">Log out</button>
                  </LogoutForm>
                  <a className="btn btn-ed-primary" href="/accounts/dashboard/">My dashboard</a>
                </>
              ) : (
                <>
                  <AppLink className="nav-link" href="/accounts/login/">Login</AppLink>
                  <a className="btn btn-ed-primary" href="/accounts/register/">Get Started</a>
                </>
              )}
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
}
