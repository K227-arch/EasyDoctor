import { useAuth } from '../auth/AuthContext.jsx';
import BaseLayout from '../layouts/BaseLayout.jsx';
import Footer from '../components/Footer.jsx';
import Navbar from '../components/Navbar.jsx';

/* templates/403.html: shown when a signed-in user opens another role's page. */
export default function ForbiddenPage() {
  const { authenticated } = useAuth();
  return (
    <BaseLayout title="Access denied | EasyDoctor" navbar={<Navbar />} footer={<Footer />}>
      <section className="auth-section">
        <div className="container">
          <div className="auth-card auth-card-narrow text-center">
            <span className="icon-tile"><i className="bi bi-lock" aria-hidden="true"></i></span>
            <h1 className="auth-title">You can&apos;t open this page</h1>
            <p className="text-muted-ed">This page belongs to a different type of account.</p>
            {authenticated
              ? <a className="btn btn-ed-primary btn-lg w-100" href="/accounts/dashboard/">Go to my dashboard</a>
              : <a className="btn btn-ed-primary btn-lg w-100" href="/">Go to the home page</a>}
          </div>
        </div>
      </section>
    </BaseLayout>
  );
}
