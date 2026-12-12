import PublicLayout from '../layouts/PublicLayout.jsx';

/*
 * A URL that neither React nor Django knows (Django answers it with this
 * app and status 404, see BACKEND/config/spa.py). Uses the 403 page's card.
 */
export default function NotFoundPage() {
  return (
    <PublicLayout title="Page not found | EasyDoctor">
      <section className="auth-section">
        <div className="container">
          <div className="auth-card auth-card-narrow text-center">
            <span className="icon-tile"><i className="bi bi-signpost-split" aria-hidden="true"></i></span>
            <h1 className="auth-title">Page not found</h1>
            <p className="text-muted-ed">This page does not exist or has moved.</p>
            <a className="btn btn-ed-primary btn-lg w-100" href="/">Go to the home page</a>
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
