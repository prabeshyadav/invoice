# CLAUDE.md

Invoice management system: a Django REST API, a Next.js frontend, and Celery for scheduled emails.

## Run (Docker is the default)

```bash
docker compose up -d --build                         # all services
docker compose logs -f backend frontend              # logs
docker compose run --rm --no-deps backend python manage.py test management   # backend tests
docker compose up -d --build frontend                # rebuild the UI after frontend changes
```

- Frontend: http://127.0.0.1:3000. Backend: http://127.0.0.1:8002 on the host (`backend:8000` inside compose).
- `.env` is optional because `invoice/settings.py` has dev defaults. Copy `.env.example` to set SMTP. Without it, emailing an invoice fails.
- The backend mounts the repo, so Python changes hot-reload. The frontend is a production image, so rebuild it to see UI changes.
- Migrations run on backend start. The SQLite DB is `./db.sqlite3`.
- Settings default to **production**: `DEBUG` is off and a real `SECRET_KEY` is required (`invoice/env.py::resolve_secret_key`). The dev compose sets `DEBUG=True`; running `manage.py` outside it needs `DEBUG=True` too.
- Production: `docker compose -f docker-compose.prod.yml up -d --build` (Postgres, gunicorn, WhiteNoise, Redis cache). Required `.env` variables are listed in README → "Production deployment". Health check: `GET /api/health/`.
- Cloudflare + Render deployment (README → "Cloudflare + Render deployment"): Django is public on Render, so with `PROXY_SECRET` set it answers only requests carrying `X-Proxy-Secret` (`management/middleware.py`). `backendHeaders` adds the header, which is one more reason every server-side call to Django must use it. Celery runs eagerly there, and the `cloudflare/cron` Worker replaces beat.
- Login and register are rate-limited (`throttle_scope = 'auth'`, `management/auth_views.py`) per client IP. Login, password reset and verification resend are also limited per username/email (`management/throttling.py`, scope `auth_identifier`). Django only sees the Next.js proxy, so every server-side call to Django must use `backendHeaders(request)` (`frontend/lib/session.ts`) to forward `X-Forwarded-For`; DRF trusts `TRUSTED_PROXY_COUNT` (default 1) entries from the right. Tests that hit these endpoints repeatedly should `cache.clear()` in `setUp`.
- Accounts: with `EMAIL_VERIFICATION_REQUIRED` (default on) new users are inactive until they open the emailed `/verify-email` link. Password reset emails a `/reset-password` link. Links use `FRONTEND_URL`. Logic is in `management/account.py`; views in `auth_views.py`. Dev compose prints emails to `docker compose logs backend` (console backend) unless `EMAIL_BACKEND` is set. Request endpoints (reset, resend) always return the same response so they can't be used to discover accounts.

Frontend checks (run from `frontend/`): `npm ci`, then `./node_modules/.bin/eslint lib components app` and `npm run build`.

## Backend checks without Docker

Use these when the Docker daemon isn't running. The tests need neither Docker nor Redis: the test DB is in-memory SQLite and Celery calls are patched. One-time setup (`.venv` is git-ignored): `uv venv -p 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt django-stubs djangorestframework-stubs`.

```bash
source .venv/bin/activate
DEBUG=True python manage.py test management                        # all backend tests (~8s)
DEBUG=True python manage.py test management.tests.<Class>.<test>   # one test
pyright <changed files>                                            # type check
uvx ruff check <changed files>                                     # lint; no --fix on whole files
```

- `ConcurrentPaymentTests` needs row locks, so it runs only on Postgres and is skipped on SQLite and in CI. To run it: `docker run -d --rm --name invoice-pg-test -e POSTGRES_PASSWORD=throwaway -p 127.0.0.1:55432:5432 postgres:16-alpine`, then add `DATABASE_URL=postgres://postgres:throwaway@127.0.0.1:55432/postgres` to the test command.
- pyright and ruff both start from a baseline of existing errors (about 186 and 142). pyright's are mostly Django/DRF false positives (`response.data`, `.id`, reverse relations). Fix only new errors in code you changed.

## Layout

| Path | What |
|---|---|
| `invoice/` | Django project: settings, root urls, Celery app, choice constants (`commons.py`) |
| `management/models.py` | `AddCustomer`, `Invoice`, `TableItems` (line items), `Items` (catalog) |
| `management/api.py`, `serializers.py` | DRF viewsets under `/api/` (JWT). Used by the frontend. |
| `management/pdf.py`, `templates/` | `render_to_pdf` plus the PDF (`invoice_pdf.html`) and email templates. The legacy HTML views were removed; only `/api/*` and `/admin/` are served. |
| `management/tests.py` | API tests, including a query-count test for the invoice list |
| `frontend/lib/api.ts` | Typed API client (same-origin, cookie-authenticated), formatting helpers |
| `frontend/lib/auth.tsx` | `AuthProvider` (bootstraps from `GET /api/session`), `useAuth`, `RequireAuth` |
| `frontend/lib/session.ts` | Server-only: session cookies, CSRF same-origin check, token refresh |
| `frontend/app/api/session/` | `GET` session state, `POST login` / `POST logout`. These set and clear the httpOnly JWT cookies |
| `frontend/components/ui.tsx` | Design system: class tokens (`btnPrimary`, `inputCls`, `card`, …) and components (`Card`, `PageHeader`, `StatusBadge`, …) |
| `frontend/app/api/[...slug]/route.ts` | Proxies `/api/*` to Django (`API_URL`), so there is no CORS. Adds `Authorization` from the `access` cookie and refreshes once on 401 |

## Conventions

- **Commits:** Claude may make changes, but never add a `Co-Authored-By: Claude` (or any AI-assistant co-author) trailer to a commit message. Commits are authored only by the repository owner, so Claude is not listed as a GitHub contributor.
- **Frontend:** Next.js 16 with breaking changes. Read `frontend/AGENTS.md` and `node_modules/next/dist/docs/` before using a Next API you have not checked. Pages are client components wrapped in `<RequireAuth>`. Reuse the tokens and components in `components/ui.tsx` instead of hand-writing Tailwind colours. Theme colours live in `app/globals.css` under `@theme`.
- **Icons:** Material Symbols, self-hosted at `public/fonts/`. Use `<Icon name="…" />`.
- **API:** Django needs trailing slashes, and the proxy adds them. Lists are paginated (20 per page), so call `listAll()` to fetch every page. `GET /api/invoices/` returns lean rows (no line items, payments or activity) and takes `?customer=<id>`, `?search=` and `?status=<display status>`; `GET /api/invoices/status_counts/` counts each display status. The invoices page asks for one page at a time, so don't `listAll()` invoices there.
- **Dashboard:** `GET /api/dashboard/` returns counts, totals (billed, collected, outstanding, overdue), `by_status`, a 6-month billed/collected trend, and the 6 most recent and 5 upcoming invoices in 5 queries. The database does every sum, so only the listed invoices are loaded. The dashboard page uses it instead of downloading every invoice. Totals reuse the stored invoice totals, so they match the invoice pages to the cent: `billed` sums `Invoice.total`; `collected`, `outstanding` and `overdue` sum `amount_paid` / `balance_due`, so partial payments count. A status of `paid` always means a zero balance (marking an invoice paid by hand covers whatever wasn't recorded as payments).
- **Slow work goes to Celery:** `POST /api/invoices/{id}/send_email/` validates, queues `send_invoice_email` and returns 202. SMTP failures surface in the worker log (with retries), not in the response. It and `send_reminder` share a per-user `email` rate limit (`THROTTLE_EMAIL`, default 100/day), because the recipient is free text.
- **Auth (security-critical):** JWTs never reach browser JavaScript. `POST /api/session/login` stores `access`, `refresh` and `username` as httpOnly, `SameSite=Lax` cookies. They are Secure behind https (`x-forwarded-proto`) or when `COOKIE_SECURE=true`. The proxy ignores any client `Authorization` header and refuses to proxy `auth/token`, `auth/token/refresh` and `auth/token/blacklist`. Non-GET requests to `/api/*` must be same-origin (Origin, falling back to Referer, compared to `x-forwarded-host` or `host`); otherwise they get 403. Logout revokes the refresh token through `POST /api/auth/token/blacklist/` (simplejwt `token_blacklist`), and a password reset revokes all of the user's (`account.revoke_refresh_tokens`); an access token still works until it expires (60 min). Do not store tokens in `localStorage`.
- **Tenancy (security-critical):** `AddCustomer`, `Invoice` and `Items` have a required `owner`; line items are owned through their invoice. Every viewset must use `OwnedViewSetMixin` (`management/api.py`), which filters by `request.user` and sets the owner on create. Related fields that point at owned objects use `OwnedPrimaryKeyRelatedField`. Uniqueness (customer email, invoice number) is per owner. Every new endpoint needs a test proving another user gets 404.
- **Backend:** keep list endpoints free of N+1 queries. Every list endpoint you add or change needs an `assertNumQueries` test.
- **Stored invoice totals:** `sub_total`, `discount_amount`, `tax_amount`, `total`, `amount_paid` and `balance_due` (`TOTAL_FIELDS`) are columns, worked out only in `Invoice.compute_totals()`, so lists, filters and sums need no line items or payments. `Invoice.save()` refreshes them, and line item and payment `save()`/`delete()` refresh their invoice. Bulk writes skip this (`bulk_create`, `QuerySet.update()`/`.delete()`): call `invoice.recalculate_totals()` after them, or `invoice.replace_line_items()` to swap line items. `python manage.py recalculate_invoice_totals --check` reports out-of-date totals; without `--check` it fixes them.
- **Payments lock their invoice:** `PaymentSerializer.validate` locks the invoice row (`select_for_update`) before checking the remaining balance, so two payments at once can't overpay. This only works inside a transaction (`PaymentViewSet.create`/`update` are `@transaction.atomic`); any new code that validates payments needs one too. SQLite ignores the lock, so the local tests won't catch a missing transaction; Postgres raises an error.

## Domain gotchas

- Money is `DecimalField` (2 places), and the API returns it as strings such as `"12.50"`. Round with `money()` in `management/models.py` (cents, half up). Never use floats for money.
- Each invoice has its own `discount_percent` and `tax_percent` (0–100, default 0). Totals: `sub_total` → minus `discount_amount` = `discounted_total_amount` (taxable) → plus `tax_amount` = `total`. Show `balance_due` as the amount due: it equals `total` before any payment, and the PDF's bottom figure must match its "Balance Due" line. `Invoice.compute_totals()` and the live preview in `components/InvoiceForm.tsx` share this order and rounding, so change both together (the 0031 migration keeps a frozen copy for the backfill; leave it). Migration 0025 set `discount_percent=10` on invoices created before it, to keep their old hard-coded discount.
- Invoice numbers are generated per owner as `KIT-<highest numeric suffix + 1>`, starting at `KIT-101` (`management/utils.py`), when none is given. Hand-entered numbers that aren't `KIT-<digits>` are ignored. Generation locks the owner's user row inside the create transaction, and a duplicate that still slips through returns 400 on `invoice_number`, never 500.
- "Overdue" is not stored. It is derived when status ≠ `paid` and the due date is before today: on the frontend by `displayStatus`, and on the backend as SQL filters by `display_status_conditions` in `management/api.py` (the list's `?status=`, `status_counts` and the dashboard; today in `TIME_ZONE`). `display_status` next to it states the same rules in plain Python; only the tests use it, to check the SQL. Keep all three in sync. The stored statuses are `draft`, `sent` and `paid`.
- Choice values (currencies, salutations and so on) are duplicated in `invoice/commons.py` and `frontend/lib/api.ts`. Keep them in sync.

- Due-date reminders: beat runs `send_due_date_reminders` daily at 08:00 (`CELERY_TIMEZONE`). It queues `send_due_date_email` for each unpaid invoice due in exactly `REMINDER_DAYS_BEFORE_DUE` days (default 3). The exact-date match is what prevents duplicate emails, so keep the schedule at once a day.

## Notes

- Root `.gitignore` entries are Python-template rules. `lib/` is root-anchored (`/lib/`) on purpose: unanchored, it ignored `frontend/lib/`.
