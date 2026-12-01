# Scenario-Based IT Recommendation and Cost-Optimization System

Flask web application: role-specific scenario forms, rule-based recommendation engine, local vs Dubai landed-cost comparison, admin console, live catalogue sync.

## Run it
Windows: double-click `run.bat` (creates a virtual environment, installs the packages, starts the app on http://127.0.0.1:5050 and opens it in your browser).
Mac/Linux: `./run.sh`.

Manual:
    python -m venv venv
    venv\Scripts\activate
    pip install -r requirements.txt
    python app.py

The first start creates `it_recommender.db`, the demo accounts, and a catalogue of 300 laptop listings (150 models, each with a Nairobi and a Dubai price) loaded from `catalog_300.csv`. These prices are generated estimates, not live vendor data. To regenerate the file use `python make_catalog.py`; to start with the original 10 demo laptops instead, set `CATALOG_FILE=` (empty) before the first run. To start fresh, delete `it_recommender.db`.

**Database (PostgreSQL, as in the schema design):**
    createdb it_recommender
    export DATABASE_URL=postgresql://user:password@localhost/it_recommender
    pip install -r requirements-postgres.txt
    export SECRET_KEY=<long random string>
    python app.py

Configuration is read from environment variables: `DATABASE_URL`, `CATALOG_FILE`, `SECRET_KEY` (if unset a random key is generated once and kept in `.secret_key`; set it explicitly when running several instances), `COOKIE_SECURE=1` (behind HTTPS), `FLASK_DEBUG=1`, `PORT`, `COMPANY_NAME`, `SQLITE_PATH`, `BACKUP_DIR`, `SCRAPER_USER_AGENT`, `SCRAPER_DELAY`, `SCRAPER_DOWNLOAD_IMAGES`, `USD_AED`.
Without `DATABASE_URL` it falls back to a local SQLite file so it runs with zero setup (same 17 tables).
`schema.sql` is the PostgreSQL DDL for the 17 tables in the Deliverable 2 schema.

## Automated tests
    python run_tests.py

Drives the real app through the Flask test client against a fresh temporary SQLite database and prints one PASS/FAIL line per check (61 checks, all test cases TC01-TC28 plus regression checks for the fixes listed in CHANGES.md). Exit code is non-zero if any check fails. It has not been run against PostgreSQL.

## Live catalogue sync (scraper)
Pulls real laptop listings, prices, stock and product photos into the catalogue.

    python -m scraper.sync --sites microless newegg --pages 2 --limit 40     # run from this folder
    # or in the browser: log in as admin > Admin > Live sync > Run sync

- Lives in the `scraper/` package. Always run it with `-m` (never `python scraper/http.py`, which would shadow Python's own `http` module).
- Obeys robots.txt, waits `SCRAPER_DELAY` seconds (default 3, or the site's Crawl-delay if that is longer) between requests, and stops a site on any bot check/CAPTCHA.
- Set `SCRAPER_USER_AGENT="YourBot/1.0 (you@email.com)"` so vendors can contact you.
- Prices from Dubai sites are stored in AED; USD (Newegg) is converted at `USD_AED` in `scraper/config.py`.
- Photos are saved to `static/product_images/` when possible; if a download fails (or `SCRAPER_DOWNLOAD_IMAGES=0`) the vendor's own image link is shown instead. Admins can also paste a photo URL when adding or editing an item.
- Specs now include battery capacity in Wh when the listing states it. Scenarios return up to 9 ranked laptops.
- Existing databases are upgraded automatically on startup (adds the product columns the scraper needs).
- Sites change their HTML; if a site returns 0 listings, its parser in `scraper/sites.py` needs updating. Check each site's terms of use before scraping.

## Demo logins
| Role | Email | Password |
|---|---|---|
| Admin | admin@recommend.app | Admin123! |
| Student | student@recommend.app | Demo1234! |
| Business buyer | business@recommend.app | Demo1234! |
| Consumer | consumer@recommend.app | Demo1234! |

## What is built
- **Database:** 17 tables, PKs/FKs, indexes, CHECK/UNIQUE/NOT NULL constraints, seed data (10 laptop models, local + Dubai listings, price history, cost rates, rules).
- **Landing page (`/`):** hero with a live Dubai-vs-local landed-cost calculator (uses the admin's current rates), best-value picks with photos, how-it-works, account types.
- **Front-end (screens 1-3):** register/login/logout; role-specific scenario forms with validation; ranked recommendations; local vs Dubai landed-cost chart and breakdown; wishlist; saved scenarios; PDF export.
- **Admin panel (screen 4):** dashboard (items, low-stock alerts, last backup), catalog CRUD + search + CSV bulk import, prices and rates, rule editor, user management (register, reset password, delete), audit log, JSON backups.
- **Connections:** every page reads/writes the DB through `db.py` (parameterised queries only).
- **Also included:** forgot/reset password (signed 30-minute single-use link, shown on screen because the prototype has no mail server), help page, admin report with company name/logo/date, filtering, sorting and print-to-PDF.
- **Security:** hashed passwords, JWT in an HttpOnly cookie, role checks (RBAC), CSRF tokens, audit trail, parameterised SQL.

## Notes
- Duty, VAT, freight and FX start with default values; maintain them under Admin > Prices & rates.
- Password hashing uses Werkzeug (scrypt) instead of bcrypt from the architecture slide.
- Two-factor authentication is not included in this prototype.
