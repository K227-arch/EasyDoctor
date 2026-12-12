import { Route, Routes } from 'react-router-dom';
import { ROLES } from './auth/AuthContext.jsx';
import ProtectedRoute from './auth/ProtectedRoute.jsx';
import LoginPage from './pages/LoginPage.jsx';
import NotFoundPage from './pages/NotFoundPage.jsx';
import ProfessionalSearchPage from './pages/patient/ProfessionalSearchPage.jsx';

/*
 * The pages React renders, at the same URLs as the Django pages they
 * replace. Add a page here and to src/routes.js (and REACT_PAGES in
 * BACKEND/config/spa.py) once it is migrated.
 */
export default function App() {
  return (
    <Routes>
      <Route path="/accounts/login/" element={<LoginPage />} />
      <Route
        path="/patient/professionals/"
        element={<ProtectedRoute role={ROLES.PATIENT}><ProfessionalSearchPage /></ProtectedRoute>}
      />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
