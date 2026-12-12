import { Navigate, useLocation } from 'react-router-dom';
import { loginUrl } from '../api/client.js';
import ForbiddenPage from '../pages/ForbiddenPage.jsx';
import { useAuth } from './AuthContext.jsx';

/*
 * Only signed-in users with this role, like accounts.permissions.role_required:
 * visitors who are not signed in go to the login page (?next= this page),
 * signed-in users with another role see the "access denied" page (403.html).
 * The API checks the role again on every request.
 */
export default function ProtectedRoute({ role, children }) {
  const { loading, authenticated, user } = useAuth();
  const location = useLocation();

  if (loading) return null;
  if (!authenticated) {
    return <Navigate to={loginUrl(location.pathname + location.search)} replace />;
  }
  if (user.role !== role) return <ForbiddenPage />;
  return children;
}
