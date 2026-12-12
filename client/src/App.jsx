import { lazy, Suspense } from 'react';
import { Route, Routes } from 'react-router-dom';
import { ROLES } from './auth/AuthContext.jsx';
import ProtectedRoute from './auth/ProtectedRoute.jsx';
import HomePage from './pages/HomePage.jsx';
import LoginPage from './pages/LoginPage.jsx';
import NotFoundPage from './pages/NotFoundPage.jsx';
import ChatPage from './pages/ChatPage.jsx';
import BookingPaymentPage from './pages/patient/BookingPaymentPage.jsx';
import AppointmentsPage from './pages/patient/AppointmentsPage.jsx';
import FindHealthcarePage from './pages/patient/FindHealthcarePage.jsx';
import NotificationsPage from './pages/patient/NotificationsPage.jsx';
import PatientDashboardPage from './pages/patient/PatientDashboardPage.jsx';
import ProfessionalDetailPage from './pages/patient/ProfessionalDetailPage.jsx';
import ProfessionalSearchPage from './pages/patient/ProfessionalSearchPage.jsx';
import HospitalDetailPage from './pages/admin/hospitals/HospitalDetailPage.jsx';
import HospitalFormPage from './pages/admin/hospitals/HospitalFormPage.jsx';
import HospitalImportPage from './pages/admin/hospitals/HospitalImportPage.jsx';
import HospitalListPage from './pages/admin/hospitals/HospitalListPage.jsx';

// The booking form brings the map (Leaflet), so it loads only when opened.
const RequestAppointmentPage = lazy(() => import('./pages/patient/RequestAppointmentPage.jsx'));

/*
 * The pages React renders, at the same URLs as the Django pages they
 * replace. Add a page here and to src/routes.js (and REACT_PAGES in
 * BACKEND/config/spa.py) once it is migrated.
 */
export default function App() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/accounts/login/" element={<LoginPage />} />
      <Route
        path="/patient/appointments/"
        element={<ProtectedRoute role={ROLES.PATIENT}><AppointmentsPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/dashboard/"
        element={<ProtectedRoute role={ROLES.PATIENT}><PatientDashboardPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/find-healthcare/"
        element={<ProtectedRoute role={ROLES.PATIENT}><FindHealthcarePage /></ProtectedRoute>}
      />
      <Route
        path="/patient/notifications/"
        element={<ProtectedRoute role={ROLES.PATIENT}><NotificationsPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/professionals/"
        element={<ProtectedRoute role={ROLES.PATIENT}><ProfessionalSearchPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/professionals/:pk/"
        element={<ProtectedRoute role={ROLES.PATIENT}><ProfessionalDetailPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/professionals/:pk/request/"
        element={<ProtectedRoute role={ROLES.PATIENT}><Suspense fallback={null}><RequestAppointmentPage /></Suspense></ProtectedRoute>}
      />
      <Route
        path="/patient/payments/:reference/"
        element={<ProtectedRoute role={ROLES.PATIENT}><BookingPaymentPage /></ProtectedRoute>}
      />
      <Route
        path="/patient/appointments/:pk/chat/"
        element={<ProtectedRoute role={ROLES.PATIENT}><ChatPage role="patient" /></ProtectedRoute>}
      />
      <Route
        path="/professional/appointments/:pk/chat/"
        element={<ProtectedRoute role={ROLES.PROFESSIONAL}><ChatPage role="professional" /></ProtectedRoute>}
      />
      <Route
        path="/administration/hospitals/"
        element={<ProtectedRoute role={ROLES.ADMINISTRATOR}><HospitalListPage /></ProtectedRoute>}
      />
      <Route
        path="/administration/hospitals/new/"
        element={<ProtectedRoute role={ROLES.ADMINISTRATOR}><HospitalFormPage /></ProtectedRoute>}
      />
      <Route
        path="/administration/hospitals/import/"
        element={<ProtectedRoute role={ROLES.ADMINISTRATOR}><HospitalImportPage /></ProtectedRoute>}
      />
      <Route
        path="/administration/hospitals/:id/"
        element={<ProtectedRoute role={ROLES.ADMINISTRATOR}><HospitalDetailPage /></ProtectedRoute>}
      />
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
