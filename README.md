# Invoice Management System

A Django web application for managing customers and invoices: create customers, build line-itemed invoices, view/edit them, export invoices as PDF, and email PDF invoices and due-date reminders to customers. Scheduled reminders are sent via Celery + Celery Beat with Redis as the broker.

## Features

- **Customer management** — add, edit, view, and delete customers (`AddCustomer`), with business/individual type, currency, salutation, and contact details.
- **Invoice management** — create invoices tied to a customer (`Invoice`), with auto-incrementing invoice numbers (`KIT-101`, `KIT-102`, ...), line items (`TableItems`), subtotal/discount calculation, and status (`draft`, `sent`, `paid`).
- **PDF export** — render any invoice to PDF on demand using `xhtml2pdf`.
- **Email** — send invoice PDFs and due-date reminder emails to customers via Django's SMTP email backend.
- **Scheduled reminders** — a Celery Beat schedule runs `send_due_date_email` periodically to notify customers of upcoming due dates.
- **Auth** — registration, login, logout, and password reset pages backed by Django's auth system.
- **Admin** — Django admin is enabled for `AddCustomer`, `Invoice`, and `TableItems`.

## Tech Stack

- **Backend:** Django 6.0
- **Task queue:** Celery 5.6 with Redis as the broker, Celery Beat for scheduling
- **PDF generation:** xhtml2pdf
- **Database:** SQLite (default, via `db.sqlite3`)
- **Frontend:** Django templates + Bootstrap

## Project Structure

```
invoice/            # Django project: settings, URLs, Celery app, shared choices (commons.py)
management/          # Main app: models, views, forms, URLs, Celery tasks, admin
  migrations/        # Database migrations
templates/           # HTML templates (auth, customers, invoices, PDF, email)
static/              # CSS, JS, and images
manage.py            # Django management entry point
requirements.txt     # Python dependencies
```

### Key models (`management/models.py`)

| Model | Purpose |
|---|---|
| `AddCustomer` | Customer profile: type, contact, currency, social links |
| `Invoice` | Invoice header: customer, invoice number, dates, subject, status |
| `Items` | Reusable catalog item (goods/services, price, tax, unit) |
| `TableItems` | Line item on an invoice (details, quantity, rate, computed amount) |

## Prerequisites

- Python 3.13+
- Redis (required for Celery broker/scheduled emails)
- An SMTP account for sending email (Gmail SMTP is configured by default)

## Setup

### Option A — Docker (recommended)

Runs backend (Django API + HTML), frontend (Next.js), Redis, and Celery
worker/beat together. Host port 8000 is assumed taken, so the API is exposed
on host port **8002** and the frontend on **3000**.

```bash
docker compose up -d --build
```

- Frontend: http://127.0.0.1:3000
- Backend API/HTML: http://127.0.0.1:8002
- Migrations run automatically on backend startup. The container reuses the
  mounted `db.sqlite3`; Redis inside compose is internal only (a host
  redis-server on 6379 keeps working for local dev).

```bash
docker compose logs -f backend frontend   # follow logs
docker compose down                       # stop everything
docker compose run --rm --no-deps backend python manage.py test management   # backend tests
```

- `.env` is optional (settings have dev defaults). Copy `.env.example` to `.env`
  and fill in SMTP credentials to make "Email invoice" work.
- The frontend runs as a production build; after UI changes run
  `docker compose up -d --build frontend`.

### Option B — local virtualenv

1. **Clone and create a virtual environment**
   ```bash
   python -m venv venv
   source venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Enable development mode**

   Settings default to production (`DEBUG` off, a real `SECRET_KEY` required).
   For local work run `export DEBUG=True`, which also enables the built-in
   development secret key and SQLite.

4. **Run migrations**
   ```bash
   python manage.py migrate
   ```

5. **Create a superuser** (for `/admin/`)
   ```bash
   python manage.py createsuperuser
   ```

6. **Start Redis** (required for Celery)
   ```bash
   redis-server
   ```

7. **Run the development server**
   ```bash
   python manage.py runserver
   ```

8. **Run Celery worker and beat scheduler** (in separate terminals, for emailed reminders)
   ```bash
   celery -A invoice worker -l info
   celery -A invoice beat -l info
   ```

## Production deployment

`docker-compose.prod.yml` runs PostgreSQL, gunicorn (migrations on start),
Celery worker + beat, Redis and the Next.js frontend. Static files are served
by WhiteNoise. Put a TLS-terminating reverse proxy (Caddy, nginx or a load
balancer) in front of the frontend port; it forwards `/api/*` to Django.

1. Create `.env` next to the compose file (required):

   | Variable | Required | Default | Purpose |
   |---|---|---|---|
   | `SECRET_KEY` | yes | — | 50+ random characters. Startup fails if missing or `django-insecure-…` while `DEBUG` is off. Generate: `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
   | `POSTGRES_PASSWORD` | yes | — | Database password, read from `.env` by both Postgres and Django (any characters) |
   | `POSTGRES_USER` / `POSTGRES_DB` | no | `invoice` | Database user and name |
   | `ALLOWED_HOSTS` | yes | `localhost,127.0.0.1,backend` | Your domain(s). Keep `backend`: the frontend proxy and healthcheck use it |
   | `CSRF_TRUSTED_ORIGINS` | for `/admin` | — | e.g. `https://invoice.example.com` |
   | `SECURE_HSTS_SECONDS` | recommended | `0` | e.g. `31536000` once HTTPS works everywhere |
   | `SECURE_HSTS_INCLUDE_SUBDOMAINS` | no | `False` | Only if every subdomain is HTTPS |
   | `EMAIL_*`, `DEFAULT_FROM_EMAIL` | for email | — | SMTP for invoice emails, reminders, verification and password reset |
   | `FRONTEND_URL` | yes | `http://127.0.0.1:3000` | Public URL of the app; links in verification and reset emails point here |
   | `EMAIL_VERIFICATION_REQUIRED` | no | `True` | New accounts stay inactive until the emailed link is opened |
   | `GUNICORN_WORKERS` / `GUNICORN_TIMEOUT` | no | `3` / `60` | Web server tuning |
   | `THROTTLE_AUTH` / `THROTTLE_ANON` / `THROTTLE_USER` | no | `10/min` / `200/hour` / `5000/hour` | API rate limits (login/register use `auth`) |
   | `THROTTLE_AUTH_IDENTIFIER` | no | `10/min` | Extra limit per username (login) or email (password reset, verification resend), regardless of IP |
| `THROTTLE_EMAIL` | no | `100/day` | Invoice emails and payment reminders per user (`send_email` and `send_reminder` share it) |
   | `TRUSTED_PROXY_COUNT` | no | `1` | Proxies that append to `X-Forwarded-For` before Django. Rate limits key on the client IP the outermost trusted proxy recorded. Keep `1` for reverse proxy → Next.js → Django; add one per extra appending proxy (e.g. a CDN) |
   | `CONN_MAX_AGE` | no | `60` | Seconds to keep DB connections open |
   | `LOG_LEVEL` / `DJANGO_LOG_LEVEL` | no | `INFO` | Console log levels |
   | `FRONTEND_PORT` | no | `3000` | Host port for the frontend |
   | `REMINDER_DAYS_BEFORE_DUE`, `TIME_ZONE` | no | `3`, `UTC` | Reminder schedule |

   The compose file sets `DEBUG=False`, `POSTGRES_HOST=db`, `CELERY_BROKER_URL` and
   `CACHE_URL` (Redis, so rate limits are shared across workers) itself.

   The reverse proxy must set `X-Forwarded-For` to the client address: nginx
   `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` (Caddy does
   it by default). Without it, each visitor's own header is used for the
   per-IP limits; the per-username/email limit still applies.

2. Start it and create an admin user:

   ```bash
   docker compose -f docker-compose.prod.yml up -d --build
   docker compose -f docker-compose.prod.yml exec backend python manage.py createsuperuser
   ```

3. `GET /api/health/` returns `{"status": "ok"}` when Django and the database
   are up; point uptime monitoring at it. Check settings with
   `docker compose -f docker-compose.prod.yml exec backend python manage.py check --deploy`
   (`security.W008` is expected: HTTPS redirects belong to the reverse proxy).

## Cloudflare + Render deployment

A free setup: the frontend on Cloudflare Workers, Django on Render.

- `frontend/` is a Worker built with OpenNext (`npm run deploy`). That build
  turns off Cache Components, which hang on Workers. `API_URL` in
  `frontend/wrangler.jsonc` points at the Render service.
- `render.yaml` runs the repo-root `Dockerfile` on Render's free plan.
  PostgreSQL is external (for example Neon), because Render's free database is
  deleted after 30 days.
- The backend URL is public, so Django answers only requests that carry
  `X-Proxy-Secret: $PROXY_SECRET` (`management/middleware.py`). Only
  `/api/health/` is open, for Render's health check. The frontend adds the
  header in `backendHeaders`.
- There is no Redis and no Celery worker. `CELERY_TASK_ALWAYS_EAGER` sends
  email inside the request. The `cloudflare/cron` Worker replaces beat: every
  day at 08:00 UTC it POSTs to `/api/internal/due-date-reminders/` with
  `X-Cron-Secret`.

Render's free service sleeps after 15 idle minutes, and the next request can
take about a minute.

Secrets (the same value wherever a name repeats):

| Where | Secrets |
|---|---|
| Render | `PROXY_SECRET`, `CRON_SECRET`, `DATABASE_URL` (with `?sslmode=require`), `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL`, `FRONTEND_URL` |
| `frontend` Worker | `PROXY_SECRET` |
| `cloudflare/cron` Worker | `PROXY_SECRET`, `CRON_SECRET` |

1. Create the Render service from `render.yaml` (Dashboard → New → Blueprint)
   and fill in the secrets it asks for.
2. `cd frontend && npm ci && npx wrangler login && npm run deploy`, then
   `npx wrangler secret put PROXY_SECRET`. Set `FRONTEND_URL` on Render to the
   printed URL, because email links use it.
3. `cd cloudflare/cron && npm ci && npx wrangler deploy`, then
   `npx wrangler secret put CRON_SECRET` and `npx wrangler secret put PROXY_SECRET`.

Logs: Render's dashboard, and `npx wrangler tail` in either Worker folder.

## URLs

| Path | View | Description ||---|---|---|
| `/` | `Customer` | Add customer / customer list landing page |
| `/login/` | `loginPage` | Login |
| `/logout/` | `logoutUser` | Logout |
| `/register` | `register` | Create a new user account |
| `/reset` | `ResetPassword` | Password reset page |
| `/table` | `tableView` | List of customers |
| `/delete/<id>/` | `DeleteCustomer` | Delete a customer |
| `/customerview/<id>/` | `CustomerViewPage` | Customer detail with their invoices and total |
| `/editcustomer/<id>` | `EditCustomer` | Edit a customer |
| `/invoice/` | `InvoiceView` | Create an invoice with line items |
| `/invoicelist` | `InvoiceListView` | List of all invoices |
| `/invoice-detail/<id>/` | `IndexView` | Invoice detail view |
| `/edit/<id>/` | `EditView` | Edit an invoice |
| `/pdf/<id>/` | `pdf` | Download invoice as PDF |
| `/items/` | `ItemView` | Items page |
| `/email` | `email` | Email page |
| `/admin/` | Django admin | Manage data via Django admin |

## REST API (JWT)

The same data is available as JSON under `/api/` (HTML pages above are untouched).
All endpoints except registration and token issue require authentication via
`Authorization: Bearer <access-token>`.

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/auth/register/` | Create user (`username`, `email`, `password`). Returns `verification_required`; when true the account is inactive until the emailed link is used |
| `POST` | `/api/auth/token/` | Obtain access + refresh tokens (unverified accounts get "Please verify your email before signing in.") |
| `POST` | `/api/auth/token/refresh/` | Refresh the access token |
| `POST` | `/api/auth/token/blacklist/` | Revoke a refresh token (`refresh`). The frontend's logout calls it; a password reset revokes all of the user's refresh tokens |
| `POST` | `/api/auth/verify-email/` | Activate an account (`uid`, `token` from the email link) |
| `POST` | `/api/auth/verify-email/resend/` | Re-send the verification link (`email`); always the same 200 response |
| `POST` | `/api/auth/password-reset/` | Email a reset link (`email`); always the same 200 response |
| `POST` | `/api/auth/password-reset/confirm/` | Set a new password (`uid`, `token`, `new_password`) |
| `GET/POST` | `/api/customers/` | List / create customers |
| `GET/PUT/PATCH/DELETE` | `/api/customers/{id}/` | Customer detail |
| `GET/POST` | `/api/invoices/` | List / create invoices (accepts nested `line_items`; `invoice_number` auto-generated as `KIT-10x` if omitted) |
| `GET/PUT/PATCH/DELETE` | `/api/invoices/{id}/` | Invoice detail (includes `sub_total`, `discount_amount`, `discounted_total_amount`) |
| `GET` | `/api/invoices/{id}/pdf/` | Download invoice as PDF |
| `POST` | `/api/invoices/{id}/send_email/` | Email invoice PDF (`to`, `subject`, `message` optional; defaults to the customer) |
| `GET/POST` | `/api/line-items/` | Line items (filter: `?invoice={id}`) |
| `GET/POST` | `/api/items/` | Reusable catalog items |

Quick start:

```bash
curl -X POST http://127.0.0.1:8001/api/auth/token/ \
  -H 'Content-Type: application/json' \
  -d '{"username":"you","password":"secret"}'
curl http://127.0.0.1:8001/api/invoices/ \
  -H "Authorization: Bearer <access-token>"
```

## Frontend (Next.js)

`frontend/` is a Next.js 16 + Tailwind app for the API above: login/register,
dashboard, customer CRUD, invoice CRUD with line items, invoice PDF download,
email sending, and catalog items. The browser calls same-origin `/api/*`,
which Next.js proxies to Django (see `frontend/app/api/[...slug]/route.ts`),
so no CORS setup is needed.

Login state lives in httpOnly cookies set by Next.js (`/api/session/login`,
`/api/session/logout`, `GET /api/session`). The proxy turns the `access`
cookie into a `Bearer` header for Django and refreshes it when it expires, so
tokens are never readable from JavaScript. Mutating requests must be
same-origin (Origin/Referer check). Behind a TLS-terminating reverse proxy, forward
`X-Forwarded-Proto` and `X-Forwarded-Host` (or set `COOKIE_SECURE=true`).

```bash
# Terminal 1 — Django API
python manage.py runserver 127.0.0.1:8001

# Terminal 2 — frontend
cd frontend && npm install && npm run dev -- --port 3000
```

Open http://127.0.0.1:3000. To point at another backend, set `API_URL`
(e.g. `API_URL=http://127.0.0.1:8001`) — see `frontend/.env.example`.

## Notes

- `requirements.txt` pins `Django==6.0.6`, but the codebase (`invoice/settings.py`) is annotated as generated for Django 4.1 — confirm compatibility before deploying.
- Settings default to production (`DEBUG` off). The dev `docker-compose.yml` sets `DEBUG=True`; see "Production deployment" for everything else.
