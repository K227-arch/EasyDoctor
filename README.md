# EasyDoctor

EasyDoctor is a web platform for booking **home healthcare visits in Uganda**.
Patients find verified healthcare professionals (doctors, nurses, midwives,
clinical officers and others), pick a home-care service and an open time slot,
and request a visit. Professionals accept or reject the request, and EasyDoctor
administrators verify professionals and keep the platform running.

## What it does

**Patients**
- Register and keep a profile (district, address).
- Search for professionals by service, district, professional title, practice
  type and availability.
- Request a home visit in a professional's open slot, and cancel it if needed.
- Receive in-app notifications and reminders about their appointments.

**Healthcare professionals**
- Register with their council registration number (UMDPC, UNMC, AHPC, PSU).
- Choose which home-care services they offer from a fixed catalogue.
- Publish availability slots.
- Accept, reject, complete or cancel appointment requests.
- Request affiliations with approved hospitals and clinics (each request starts
  as Pending; an administrator approves or rejects it).

**Administrators**
- Verify professionals by checking them by hand on the
  [Uganda eHealth Professionals Portal](https://www.ehealthlicense.go.ug/).
  Only professionals who are verified **and** have at least one approved
  affiliation with an approved hospital appear in search or can be booked.
- Approve or reject hospitals and affiliations.
- Manage the service catalogue, user accounts and appointments from the
  administrator dashboard.

## Tech stack

- **Backend:** Python, Django 6.1
- **Database:** PostgreSQL
- **Frontend:** Django templates with plain CSS and JavaScript, being migrated
  page by page to **React + Vite** (in `client/`). The login page and the
  patient Find Professionals page are migrated; the rest are still templates.
- **API for React:** Django REST Framework, with Django's session login and CSRF
- **Images:** Pillow, for profile pictures and hospital logos

## Project layout

```
EasyDoctor/
├── BACKEND/                Django project (run all commands from here)
│   ├── config/             Settings, root URLs, home page
│   ├── accounts/           Users, roles, login, registration, password reset
│   ├── patients/           Patient profiles and patient dashboard
│   ├── professionals/      Professional profiles and professional dashboard
│   ├── verification/       Admin verification of professionals' registrations
│   ├── hospitals/          Hospitals and professionals' hospital affiliations
│   ├── services/           Home-care service catalogue and professionals' services
│   ├── availability/       Professionals' availability slots
│   ├── appointments/       Booking and the appointment workflow
│   ├── notifications/      In-app notifications and reminders
│   ├── discovery/          Patient-facing professional search
│   ├── administration/     Administrator dashboard
│   ├── api/                JSON API for the React frontend
│   ├── templates/          HTML templates for the pages not yet migrated to React
│   ├── static/             CSS, JavaScript, images for those templates and /admin/
│   ├── requirements.txt
│   ├── .env.example        Template for your local settings
│   └── TESTING.md          How to run the tests
└── client/                 React + Vite frontend (see client/README.md)
```

Each app keeps its rules in its models and in a `services.py` module. Views and
APIs should call these service functions rather than change models directly,
so permission checks and validation stay in one place.

## Getting started

### Prerequisites

- **Python 3.12 or newer** (the project is developed on Python 3.14)
- **PostgreSQL** (14 or newer recommended)
- **Node.js 20 or newer** (only for the React frontend in `client/`)
- Git

### 1. Clone the repository

```bash
git clone https://github.com/RugumayoA/EasyDoctor.git
cd EasyDoctor/BACKEND
```

### 2. Create a virtual environment and install the dependencies

Windows (PowerShell):

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Create the database

In `psql` (or pgAdmin), create a database and a user that owns it:

```sql
CREATE USER easydoctor_user WITH PASSWORD 'your-db-password';
CREATE DATABASE easydoctor OWNER easydoctor_user;
-- needed so the test runner can create its test database:
ALTER USER easydoctor_user CREATEDB;
```

### 4. Configure your environment

Copy the example settings file and fill in your values:

```bash
cp .env.example .env        # Windows: copy .env.example .env
```

At a minimum, set:

| Variable | What to put there |
|---|---|
| `DJANGO_SECRET_KEY` | A random key. Generate one with `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"` |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | The database you created in step 3 |

Leave `DJANGO_EMAIL_DELIVERY=console` for local work. Emails such as password
reset links are then printed in the terminal where the server runs.

**Never commit `.env`.** It is already listed in `.gitignore`.

### 5. Set up the database tables

```bash
python manage.py migrate
```

This creates the tables and also loads the home-care service catalogue.

### 6. Create an administrator account

```bash
python manage.py createsuperuser
```

You'll be asked for an email, first name, last name and password. The account
gets the Administrator role and staff access automatically.

### 7. Run the server

```bash
python manage.py runserver
```

Open <http://127.0.0.1:8000/>.

| URL | What it is |
|---|---|
| `/` | Home page |
| `/accounts/` | Login, registration, password reset |
| `/patient/` | Patient dashboard |
| `/professional/` | Professional dashboard |
| `/administration/` | Administrator dashboard |
| `/admin/` | Django admin |
| `/api/discovery/` | Professional search API |
| `/api/` | JSON API for the React frontend |

### 8. Run the React frontend (optional, in a second terminal)

The login page and the patient Find Professionals page are now React pages.
To work on them, keep `runserver` running and start Vite:

```bash
cd client
npm install        # first time only
npm run dev
```

Open <http://localhost:5173/>. Vite serves the React pages and passes
everything else (the API, the other pages, static files, the Django admin) to
Django on port 8000, so the whole site works from this one address. See
[client/README.md](client/README.md) for details and the production build.

## Trying it out locally

A newly registered professional is **not** visible to patients until they are
verified and offer at least one service. To see the whole booking flow:

1. Register a professional at `/accounts/` and fill in their profile.
2. As the professional, choose at least one service and add an availability
   slot in the future.
3. Log in as your administrator and verify the professional in the
   administrator dashboard (Verification section).
4. Register a patient, search for the professional, and request a visit.
5. Log back in as the professional and accept the request.

## Running the tests

From `BACKEND`, with the virtual environment active:

```bash
python manage.py test --exclude-tag=concurrency   # everyday run
python manage.py test                             # full suite, before merging
```

The tests use a temporary `test_<DB_NAME>` database and never touch your real
data. See [BACKEND/TESTING.md](BACKEND/TESTING.md) for details.

## Useful management commands

| Command | What it does |
|---|---|
| `python manage.py send_appointment_reminders` | Reminds patients and professionals of accepted appointments starting in the next 24 hours (`--hours N` to change). Safe to run repeatedly; schedule it hourly with Task Scheduler or cron. |
| `python manage.py sync_booking_payments` | Checks open booking payments with MakyPay, makes the appointments of paid ones and closes payments not approved within 3 minutes, so bookings go through even if the patient closes the page. Safe to run repeatedly; **schedule it every minute** in production (Task Scheduler or cron). |
| `python manage.py seed_home_care_services` | Adds any missing catalogue categories and services. Never overwrites changes made in the admin. |

## Key business rules

These are the rules most likely to surprise you when you work on the code:

- **Times are Kampala time** (`Africa/Kampala`, UTC+3), whatever the server's timezone.
- **Only currently verified professionals can be found or booked.** If a
  professional's licence expires, or their registration details change, they
  stop counting as verified until they are checked again.
- **Professionals can't verify themselves.** Verification decisions are history
  and can't be edited or deleted.
- **One booking per slot.** The database enforces this, and booking locks the
  slot so two simultaneous requests can't both succeed.
- **Appointment statuses:** Pending → Accepted, Rejected or Cancelled;
  Accepted → Completed or Cancelled. Professionals and administrators must give
  a reason when they cancel.
- **Appointments, verifications and notifications are never deleted.** They are
  cancelled or closed instead and kept as history.
- **Licence verification and hospital affiliation are separate requirements.**
  New bookings need both (plus an active account, a complete profile and an
  active service); neither one counts as the other. Appointments requested
  before the affiliation requirement keep the earlier rules.

## Production settings

Before deploying, set in `.env`:

- `DJANGO_DEBUG=False`
- `DJANGO_ALLOWED_HOSTS` to your domain
- `DJANGO_SECURE_SSL_REDIRECT=True` and `DJANGO_SECURE_HSTS_SECONDS` (for example `31536000`) when serving over HTTPS
- `DJANGO_EMAIL_DELIVERY=smtp` and the `EMAIL_*` values for your email provider

Then run `python manage.py collectstatic` and serve the app through a WSGI
server such as Gunicorn or Waitress.
