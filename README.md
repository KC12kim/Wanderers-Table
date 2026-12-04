# The Wanderer's Table — Reservation System

A restaurant website with table and event reservations, built for **IT 412 Platform Technologies**.

| Layer | Technology |
|---|---|
| Front end | HTML, CSS, JavaScript (Jinja templates) |
| Back end | Python 3 + Flask, served by Gunicorn |
| Database | Supabase (managed PostgreSQL) |
| Hosting (PaaS) | Render Web Service |

```
Browser ──HTTPS──▶ Render (Flask app) ──SQL over TLS──▶ Supabase PostgreSQL
```

## Features

- **Customers:** browse the menu (loaded from the database), book a regular table or the whole restaurant for an event, see the live price, pay a 50% downpayment by scanning the restaurant's GCash QR code and entering the GCash reference number, download a receipt, and check their booking status any time under **My Booking** with their reservation ID.
- **Business rules (checked on the server):** open 10:00 AM–11:00 PM, regular bookings up to 2 hours and events up to 6 hours, no past dates, at most 20 regular guests at a time, events need an empty slot, and prices are calculated on the server.
- **Admin (the only staff account):** log in, view active reservations and history, search, confirm each GCash downpayment by entering the amount received (the balance updates), mark bookings Completed or Cancelled, and manage the menu.

## Pricing rules

The restaurant has **10 tables**. Each table comes with 4 chairs and can take up to 2 more (6 max).

| | Regular | Event (whole restaurant) |
|---|---|---|
| Tables | 1–2 per booking (10 in use at once, max) | 1–10 |
| Guests | up to the seats booked | up to 50 |
| Length | 30 min – 2 hours, in 30-minute steps | 1 – 6 hours, in 1-hour steps |
| Start times | every 30 minutes | on the hour |
| Booking ahead | any time | at least 1 week |
| Overtime (paid at the restaurant) | up to 30 min, Php 50 per table | up to 1 hour, Php 100 per table |

**Price (both types):** Php 200 per table + Php 100 per table per hour (Php 50 per half hour)
+ Php 50 per additional chair. Customers pay 50% by GCash when booking.
The overtime allowance is kept free in the schedule, so a guest who stays longer never clashes
with the next booking.

---

## Theme (green or cream)

The site has two color themes that share the same logo. Pick one in `.env` (or in Render's environment variables):

```
SITE_THEME=green   # deep green background, cream text (default)
SITE_THEME=cream   # cream background, green text
```

Restart the server after changing it. All brand colors live in `static/css/theme.css`, and the logo is drawn by `templates/_brand.html`, so it changes color with the theme.

## REST API

All request and response bodies are JSON.

| Method | Route | Who | Success | Errors |
|---|---|---|---|---|
| GET | `/api/health` | anyone | 200 | 503 if the DB is unreachable |
| GET | `/api/menu` | anyone | 200 | |
| POST | `/api/reservations/quote` | anyone | 200 (price, no save) | 400, 409 |
| **POST** | **`/api/reservations`** | anyone | **201 Created** | **400**, 409 |
| GET | `/api/reservations/<id>` | anyone with the ID (no email/phone unless admin) | 200 | 404 |
| **GET** | **`/api/reservations?view=active\|history&q=`** | admin | **200** | 400, 401 |
| POST | `/api/reservations/<id>/payment` `{"amount_received": 200}` | admin | 200 | 400, 401, 404, 409 |
| PATCH | `/api/reservations/<id>` `{"state": "COMPLETED"\|"CANCELLED"}` | admin | 200 | 400, 401, 404, 409 |
| POST | `/api/auth/login` | anyone | 200 | 400, 401 |
| POST | `/api/auth/logout` | anyone | 200 | |
| GET / PATCH | `/api/auth/me` | admin | 200 | 400, 401, 409 |
| POST | `/api/auth/forgot-password` `{"email"}` | anyone | 200 (same reply whether or not the email exists) | 400 |
| POST | `/api/auth/reset-password` `{"token", "password"}` | anyone with an emailed link | 200 | 400 |

Example `POST /api/reservations` body:

```json
{
  "reservation_type": "event",
  "name": "Juan Dela Cruz",
  "email": "juan@example.com",
  "contact_number": "09171234567",
  "number_of_guests": 10,
  "occasion": "Birthday",
  "date": "2026-12-30",
  "start_time": "18:00",
  "hours": 2,
  "tables": 3,
  "extra_chairs": 2,
  "payment_reference": "1234567890123"
}
```

---

## 1. Set up Supabase (database)

1. Create a free project at <https://supabase.com>. Pick the **Southeast Asia (Singapore)** region and save the database password.
2. Open **SQL Editor → New query**, paste the whole of [`schema.sql`](schema.sql), and click **Run**. This creates the `users`, `reservations` and `menu_items` tables and adds a starter menu.
3. Click **Connect** (top of the project page) and copy the **Session pooler** connection string.
   > Use the *Session pooler* string, not the *Direct connection*. The direct connection only works over IPv6, and Render can't reach it.

## 2. Run locally

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env        # macOS/Linux: cp .env.example .env
```

Edit `.env`:
- `DATABASE_URL`: the Session pooler string, with your password filled in. If the password has special characters such as `@`, `#` or `/`, URL-encode them, or reset the password to letters and numbers only.
- `SECRET_KEY`: generate one with `python -c "import secrets; print(secrets.token_hex(32))"`.

Create the admin account (you'll be asked for the password):

```bash
python scripts/create_user.py admin admin "Restaurant Admin"
```

Start the app at <http://127.0.0.1:5001>:

```bash
python app.py
```

The admin logs in at `/login`, which is also linked from the icon in the footer.

## 3. Deploy to Render (PaaS)

1. Push this folder to a **public GitHub repository**. `.env` is git-ignored, so keep it that way.
2. In Render, go to **New → Web Service** and connect the repo.
   - **Runtime:** Python 3
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 60`
   - **Instance type:** Free
3. Under **Environment**, add:
   - `DATABASE_URL`: the Supabase Session pooler string
   - `SECRET_KEY`: a long random string
   - `PYTHON_VERSION`: `3.12.8`
4. Under **Settings**, set **Health Check Path** to `/api/health`.
5. Click **Create Web Service**. Each `git push` triggers a new automatic build. Your public URL is `https://<service-name>.onrender.com`.

You can use [`render.yaml`](render.yaml) instead: **New → Blueprint** reads the same settings from the repo.

> On the free plan, the service sleeps after about 15 minutes of inactivity. The first request after that takes around 30–60 seconds. Open the site once before a demo.

## 4. Test

**Automated tests** (no database needed; they use an in-memory stand-in):

```bash
pip install pytest
python -m pytest -q
```

**Postman (testing evidence):** import [`docs/postman_collection.json`](docs/postman_collection.json). Set the collection variables `baseUrl` (your `.onrender.com` URL), `adminUsername` and `adminPassword`, then click **Run collection**. The 15 requests cover 200, 201, 400, 401, 404 and 409 responses. Screenshot the results.

## Project structure

```
app.py                  entry point (gunicorn app:app)
cafe/
  __init__.py           app factory, error handlers, config
  booking.py            business rules: hours, pricing, validation, conflicts
  repository.py         all SQL (Supabase/PostgreSQL)
  api.py                REST API routes
  pages.py              HTML page routes
  auth.py               login/session helpers and role checks
templates/              Jinja HTML pages (shared header, footer, booking modals)
static/css, js, images  front-end assets
schema.sql              database tables and starter menu
scripts/create_user.py  create admin accounts
tests/                  pytest suite
docs/                   Postman collection
render.yaml             Render blueprint
```

---

## Forgot password (email)

The admin account has an email address. On the login page, **Forgot password?** emails a link
that lets the person choose a new password. Links work once and expire after 30 minutes.

**Option A: Brevo (recommended, works on Render's free plan).** Create a free account at
<https://www.brevo.com>, verify a sender email under *Senders, Domains & Dedicated IPs → Senders*,
create an API key under *SMTP & API → API Keys*, then set:

| Variable | Example |
|---|---|
| `BREVO_API_KEY` | `xkeysib-...` |
| `MAIL_FROM` | `The Wanderer's Table <yourrestaurant@gmail.com>` (must be the verified sender) |

**Option B: SMTP** (used when `BREVO_API_KEY` is not set). Set these environment variables
(in `.env` locally, and in Render → Environment):

| Variable | Example |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USERNAME` | `yourrestaurant@gmail.com` |
| `SMTP_PASSWORD` | a Gmail **App Password** (Google Account → Security → 2-Step Verification → App passwords) |
| `MAIL_FROM` | `The Wanderer's Table <yourrestaurant@gmail.com>` |

If neither `BREVO_API_KEY` nor `SMTP_HOST` is set, no email is sent and the reset link is printed in the server log instead.

---

## GCash payment (QR code)

Customers pay a **50% downpayment** by scanning the restaurant's GCash QR code in the payment
step, then type the 13-digit reference number from their GCash receipt. It is saved with the booking.

The admin opens the booking on the dashboard (unchecked ones show **To check** in the Payment
column), finds that reference number in the restaurant's GCash app, clicks **Confirm Payment** and
enters the amount that actually arrived. The balance due at the restaurant is worked out from that
amount, and the customer's **My Booking** page changes from "Checking payment" to "Confirmed".

After upgrading an existing database, run the **Update 5** section of `schema.sql` in the Supabase
SQL Editor (it adds the payment columns and removes the old employee accounts).

To add the QR code: in the GCash app, open **QR → Generate QR** (or download your
GCash QR), save the image as **`static/images/gcash-qr.png`**, and redeploy.
Until then the payment step shows "QR code coming soon".
