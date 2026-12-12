/*
 * The pages that React already renders. Every other URL still belongs to
 * the Django pages: links to them are full page loads, and in development
 * Vite proxies them to Django (vite.config.js).
 *
 * Keep this list in step with REACT_PAGES in BACKEND/config/spa.py.
 */
export const REACT_PAGES = [
  '/',
  '/accounts/login/',
  '/patient/appointments/',
  '/patient/dashboard/',
  '/patient/find-healthcare/',
  '/patient/notifications/',
  '/patient/professionals/',
];

export function isReactPage(url) {
  const path = url.split(/[?#]/)[0];
  return REACT_PAGES.includes(path);
}
