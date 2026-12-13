/*
 * The pages that React already renders. Every other URL still belongs to
 * the Django pages: links to them are full page loads, and in development
 * Vite proxies them to Django (vite.config.js).
 *
 * A part written :int or :uuid matches a number or a UUID, like Django's
 * <int:pk> and <uuid:reference>.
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
  '/patient/professionals/:int/',
  '/patient/professionals/:int/request/',
  '/patient/payments/:uuid/',
  '/patient/appointments/:int/chat/',
  '/professional/appointments/:int/chat/',
  '/administration/hospitals/',
  '/administration/hospitals/new/',
  '/administration/hospitals/import/',
  '/administration/hospitals/:int/',
];

const PARTS = {
  ':int': '[0-9]+',
  ':uuid': '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}',
};

const PATTERNS = REACT_PAGES.map((page) => new RegExp(
  `^${page.split('/').map((part) => PARTS[part] || part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('/')}$`,
));

export function isReactPage(url) {
  const path = url.split(/[?#]/)[0];
  return PATTERNS.some((pattern) => pattern.test(path));
}
