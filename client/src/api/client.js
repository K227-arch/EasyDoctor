/*
 * Calls to the Django JSON API (/api/...). Same origin: the session cookie
 * goes with every request, and changes send Django's CSRF token in the
 * X-CSRFToken header (the csrftoken cookie is set by GET /api/auth/me/).
 */

export function getCookie(name) {
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : '';
}

export class ApiError extends Error {
  constructor(status, data) {
    super((data && data.detail) || `Request failed (${status})`);
    this.status = status;
    this.data = data;
  }
}

export async function api(path, { method = 'GET', body, params } = {}) {
  const query = params ? `?${new URLSearchParams(params)}` : '';
  const headers = { Accept: 'application/json' };
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    headers['X-CSRFToken'] = getCookie('csrftoken');
  }
  const response = await fetch(`${path}${query}`, {
    method,
    headers,
    credentials: 'same-origin',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}

/* A multipart POST (e.g. a message with a photo); answers like api(). */
export async function apiForm(path, formData) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { Accept: 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
    credentials: 'same-origin',
    body: formData,
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}

/*
 * POST a file (multipart/form-data) to the JSON API. The browser sets the
 * Content-Type with its boundary; the CSRF token goes in the header.
 */
export async function upload(path, fields) {
  const body = new FormData();
  for (const [name, value] of Object.entries(fields)) body.append(name, value);
  const response = await fetch(path, {
    method: 'POST',
    headers: { Accept: 'application/json', 'X-CSRFToken': getCookie('csrftoken') },
    credentials: 'same-origin',
    body,
  });
  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }
  if (!response.ok) throw new ApiError(response.status, data);
  return data;
}

/*
 * POST to one of the Django pages' own form endpoints (e.g. mark a
 * notification read, cancel an appointment), with the CSRF token as a
 * header. They answer with a redirect, which is not followed: only the
 * change matters. keepalive lets it finish when the page is then left.
 */
export async function postToPage(url, fields = {}) {
  const response = await fetch(url, {
    method: 'POST',
    headers: { 'X-CSRFToken': getCookie('csrftoken'), 'Content-Type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams(fields),
    credentials: 'same-origin',
    redirect: 'manual',
    keepalive: true,
  });
  if (!response.ok && response.type !== 'opaqueredirect') throw new ApiError(response.status, null);
}

/* Where Django's login_required would send a visitor who is not signed in. */
export function loginUrl(next) {
  return `/accounts/login/?next=${encodeURIComponent(next)}`;
}
