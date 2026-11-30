# IT Recommendation and Cost-Optimization System

**Deliverable 3 (mid-semester marking): database, front-end, admin panel, and their connections to the database.**

**Authors:** Quentine Muiruri (226642) and Sean Muiruri (227632)
**Requirements spreadsheet:** _(add link here)_

A Flask web app that recommends laptops for students, businesses and everyday consumers. It ranks laptops by value and compares the local shelf price with the landed cost of importing the same machine from Dubai (duty, freight and VAT included). Prices, stock and photos can be synced live from vendor sites.

---

## 1. Quick start

```bash
pip install -r requirements.txt
python app.py            # http://127.0.0.1:5000
```

On first run the app creates and seeds the database. With no configuration it uses a local SQLite file (`it_recommender.db`), so it runs with zero setup and the same 17 tables.

**Using PostgreSQL instead:**

```bash
createdb it_recommender
export DATABASE_URL=postgresql://user:password@localhost/it_recommender
export SECRET_KEY=<long random string>
python app.py
```

`schema.sql` holds the PostgreSQL DDL for the 17 tables.

### Demo logins

| Role | Email | Password |
|---|---|---|
| Admin | admin@recommend.app | Admin123! |
| Student | student@recommend.app | Demo1234! |
| Business buyer | business@recommend.app | Demo1234! |
| Consumer | consumer@recommend.app | Demo1234! |

---

## 2. What is new in this version

| Change | Details |
|---|---|
| **Battery capacity (Wh)** | The scraper reads Wh from listing text (for example "57Wh") and stores it as `battery_wh`. It is shown beside battery hours on the results page, landing page and PDF export. Admins can enter it in the item form (optional), and CSV import accepts an optional `battery_wh` column. |
| **More listing options** | A scenario now returns up to **9** ranked laptops instead of 3 (`TOP_N` in `engine.py`). The local vs Dubai chart shows the top 5 so it stays readable. Scraper defaults are now 3 pages and 100 listings per run (were 2 and 40). |
| **Photos from the sites or online** | If a photo cannot be downloaded, the vendor's own image link is shown instead. Admins can paste a photo URL when adding or editing an item, and CSV import accepts an optional `image_url` column. Set `SCRAPER_DOWNLOAD_IMAGES=0` to skip local downloads and always use the vendor's link. |

Notes:
- The 10 demo laptops have no Wh value. It appears on new items and on synced listings that state it.
- Some vendors block their images from being shown on other sites. Images are requested without a referrer to reduce this, but a few may still fail to load.
- The CSS is linked once, in `templates/base.html`; every page extends that template.

---

## 3. Features

**Front-end**
- Landing page with a live Dubai-vs-local landed-cost calculator (uses the admin's current rates) and best-value picks with photos.
- Register, login, logout, forgot/reset password (signed, single-use, 30-minute link).
- Role-specific scenario forms (student, business, consumer) with validation.
- Ranked recommendations with specs, battery hours and Wh, local vs Dubai landed cost, cost breakdown, links to the vendor listing.
- Wishlist, saved scenarios and PDF export.
- Help page.

**Admin panel**
- Dashboard with item count, low-stock alerts and last backup.
- Catalog: add, edit, delete, search, CSV bulk import.
- Live sync: run the scraper from the browser and watch the log.
- Prices and rates: FX, duty, VAT and freight.
- Rule editor, user management (register, reset password, delete), audit log, JSON backups.
- Report with company name, logo and date, with filtering, sorting and print-to-PDF.

**Security**
- Hashed passwords (Werkzeug scrypt), JWT in an HttpOnly cookie, role-based access control, CSRF tokens, audit trail, parameterised SQL only.

---

## 4. How the recommendation works

1. The scenario form is validated and the user's role adds rules (for example minimum RAM or storage for a course or service model).
2. Laptops are grouped by model, each with a Local and/or Dubai listing at its latest price.
3. Dubai prices are converted to KES and costed as: `price x FX + freight + duty + VAT`, using the rates the admin currently maintains.
4. The cheaper in-stock option within budget is kept, then each model gets a value score from RAM, storage, battery hours, CPU tier and any ergonomic preferences, divided by price.
5. The top 9 are saved as a scenario, bundles and recommendations, and shown to the user.

---

## 5. Live catalogue sync (scraper)

```bash
python -m scraper.sync --sites microless newegg --pages 3 --limit 100
```

Or in the browser: log in as admin, then **Admin > Live sync > Run sync**.

- Always run it with `-m` from this folder. Never run `python scraper/http.py`, which would shadow Python's own `http` module.
- It obeys `robots.txt`, waits `SCRAPER_DELAY` seconds (default 3) between requests, and stops a site on any bot check or CAPTCHA.
- Set `SCRAPER_USER_AGENT="YourBot/1.0 (you@email.com)"` so vendors can contact you.
- Prices from Dubai sites are stored in AED. USD prices (Newegg) are converted at `USD_AED` in `scraper/config.py`.
- Existing databases are upgraded automatically on startup.
- Sites change their HTML. If a site returns 0 listings, its parser in `scraper/sites.py` needs updating. Check each site's terms of use before scraping.

**Settings**

| Setting | Where | Default |
|---|---|---|
| `SCRAPER_DELAY` | environment | 3 seconds |
| `SCRAPER_USER_AGENT` | environment | student-project bot string |
| `SCRAPER_DOWNLOAD_IMAGES` | environment | `1` (set `0` to use vendor image links only) |
| `DEFAULT_PAGES`, `DEFAULT_LIMIT` | `scraper/config.py` | 3 pages, 100 listings |
| `USD_AED` | `scraper/config.py` | 3.6725 |

---

## 6. Admin CSV import

Columns:

```
vendor_id,category,brand,model,os,ram_gb,storage_gb,battery_hrs,weight_kg,screen_in,cpu_tier,price,stock
```

Optional extra columns: `battery_wh`, `image_url` (a full `https://` link).

---

## 7. Project structure

```
it_recommender/
  app.py              routes: front-end, admin, sync, PDF
  engine.py           recommendation and landed-cost engine
  db.py               database layer (PostgreSQL or SQLite), seed data
  schema.sql          PostgreSQL DDL, 17 tables
  requirements.txt
  scraper/            live catalogue sync
    sync.py  sites.py  specs.py  images.py  http.py  config.py
  templates/          pages; base.html holds the CSS link
    admin/            admin console pages
  static/
    style.css
    product_images/   downloaded product photos
  backups/            JSON backups from the admin panel
```

---

## 8. Known limitations

- Duty, VAT, freight and FX start with default values; maintain them under **Admin > Prices & rates**.
- Password hashing uses Werkzeug (scrypt) rather than the bcrypt shown on the architecture slide.
- Two-factor authentication is not included in this prototype.
- The password-reset link is shown on screen because the prototype has no mail server.
- Landed-cost figures are estimates; verify before purchase.
