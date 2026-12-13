# EasyDoctor React frontend

The EasyDoctor pages are moving from Django templates to React, one page at
a time, without changing how they look. Django remains the backend: React
gets its data from the JSON API in `BACKEND/api/`.

**Migrated so far:** `/` (home), `/accounts/login/`, `/patient/appointments/`, `/patient/dashboard/`, `/patient/find-healthcare/`, `/patient/notifications/`, `/patient/professionals/`, the booking flow
(a professional's profile `/patient/professionals/<id>/` with prices and booking fees, the booking form
`/patient/professionals/<id>/request/` with the map location picker, and the booking fee waiting page
`/patient/payments/<reference>/`) and the appointment chat (`/patient/appointments/<id>/chat/`,
`/professional/appointments/<id>/chat/`). Every other page is still a Django template.

## Stack

- React 19, React Router 7, Vite 8
- Bootstrap 5.3.3 (its own CSS and JavaScript, not react-bootstrap) and
  Bootstrap Icons 1.11.3, the same versions as the templates
- `src/styles/easydoctor.css`, the EasyDoctor design system. It is a copy of
  `BACKEND/static/css/easydoctor.css`, which the remaining Django template pages
  use. Until those pages move to React, make a style change in both files.
- The logo and favicon are in `src/assets/images/` and `public/`, so `client/`
  builds without any file from outside it.

## Running it in development

Run two terminals.

```bash
# 1. Django (from BACKEND/, with the virtual environment active)
python manage.py runserver

# 2. Vite (from client/)
npm install        # first time only
npm run dev
```

Open **<http://localhost:5173/>**, not port 8000. Vite answers the React pages
and passes everything else to Django:

- the API (`/api/`)
- the pages not migrated yet
- `/static/` and `/media/`
- the Django admin

The browser only ever talks to one address, so Django's session cookie and
CSRF protection work without any CORS setup.

If Django runs somewhere else, set `DJANGO_URL`, for example
`DJANGO_URL=http://127.0.0.1:8001 npm run dev`.

## Production build

```bash
npm run build
```

This writes `client/dist/`. Django serves its files as static files under
`/static/client/` (`collectstatic` gathers them). To make Django answer the
migrated pages with the React app, set `DJANGO_REACT_FRONTEND=True` in
`BACKEND/.env`.

That setting is off by default, so the old Django pages keep answering every
URL until each React page is confirmed. When it is on:

- `/admin/`, `/api/`, `/static/` and `/media/` are never handed to React;
- unknown URLs get React's "page not found" page with status 404.

## How it is put together

| Where | What |
|---|---|
| `src/routes.js` | The list of migrated pages. Keep it in step with `REACT_PAGES` in `BACKEND/config/spa.py`. |
| `src/App.jsx` | The routes. Role pages are wrapped in `ProtectedRoute`. |
| `src/auth/` | Who is signed in (`/api/auth/me/`), and the role checks. A visitor who is not signed in goes to login with `?next=`; another role sees the 403 page. |
| `src/layouts/` | `PublicLayout` and `AuthCard`, `AppShell`, and the role layouts `PatientLayout`, `ProfessionalLayout` and `AdminLayout`. Each matches its template's HTML and class names. |
| `src/components/FormField.jsx` | Draws a Django form field described by the API, exactly like `partials/_form_field.html`. Labels, choices, classes and errors all come from the Django form, so validation is never repeated in React. |
| `src/hooks/bootstrap.js` | Disposes Bootstrap's collapse, dropdown and offcanvas instances when React removes their elements, and keeps React's state in step with them. |
| `src/pages/` | The migrated pages. |

**Rules while migrating:**

- Same URLs, same HTML structure and class names, no visual changes.
- Links to pages that are not migrated stay normal links (`AppLink` decides
  which kind to use).
- Logging out is still a POST form to Django's `/accounts/logout/`.

## Migrating the next page

1. Add an endpoint to `BACKEND/api/` that reuses the page's existing view
   logic, form and services, and write tests for it in `BACKEND/api/tests.py`.
2. Write the page in `src/pages/`, copying the template's markup.
3. Add its path to `src/routes.js`, `src/App.jsx` and `REACT_PAGES` in
   `BACKEND/config/spa.py`.
4. Compare it with the old page at desktop and mobile widths.
5. Keep the old view and template until the React page is confirmed.
