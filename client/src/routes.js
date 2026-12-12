/*
 * The pages that React already renders. Every other URL still belongs to
 * the Django pages: links to them are full page loads, and in development
 * Vite proxies them to Django (vite.config.js).
 *
 * Keep this list in step with REACT_PAGES in BACKEND/config/spa.py.
 */
// ":id" stands for a number, as <int:pk> does in BACKEND/config/spa.py.
export const REACT_PAGES = [
  '/',
  '/accounts/login/',
  '/patient/appointments/',
  '/patient/dashboard/',
  '/patient/find-healthcare/',
  '/patient/notifications/',
  '/patient/professionals/',
  '/administration/hospitals/',
  '/administration/hospitals/new/',
  '/administration/hospitals/import/',
  '/administration/hospitals/:id/',
];

const PATTERNS = REACT_PAGES.map((page) => new RegExp(`^${page.replace(/:id/g, '\\d+')}$`));

export function isReactPage(url) {
  const path = url.split(/[?#]/)[0];
  return PATTERNS.some((pattern) => pattern.test(path));
}
