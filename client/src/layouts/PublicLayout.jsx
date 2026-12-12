import Footer from '../components/Footer.jsx';
import { PublicMessages } from '../components/Messages.jsx';
import Navbar from '../components/Navbar.jsx';
import BaseLayout from './BaseLayout.jsx';

/*
 * Public pages: base.html with the site header, messages and footer.
 * floatingNavbar: the header floats over the page's first section (home hero).
 */
export default function PublicLayout({ title, bodyClass, floatingNavbar = false, children }) {
  return (
    <BaseLayout title={title} bodyClass={bodyClass} navbar={<Navbar floating={floatingNavbar} />} footer={<Footer />}>
      <PublicMessages />
      {children}
    </BaseLayout>
  );
}

/*
 * Account pages (login, registration, password reset): one centred card,
 * as accounts/_auth_layout.html. width: "narrow" (default) or "wide".
 */
export function AuthCard({ icon = null, heading, intro = null, width = 'narrow', after = null, children }) {
  return (
    <section className="auth-section">
      <div className="container">
        <div className={`auth-card auth-card-${width}`}>
          <header className="auth-header">
            {icon}
            <h1 className="auth-title">{heading}</h1>
            {intro}
          </header>
          {children}
        </div>
        {after}
      </div>
    </section>
  );
}
