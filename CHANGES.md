# Changes made to the delivered code

## Defect reported in the document (TC28)
- Seeded demo users now get a profile row, existing databases are backfilled on start-up, and the scenario route inserts a missing profile before updating it.

## Gaps between the document and the code
- Backups: the dashboard showed `.gitkeep` instead of "never" and listed non-backup files. Only `backup_YYYYMMDD_HHMMSS.json` files are listed or downloadable now, and the dashboard shows the date and time.
- "Every mutative event is logged": wishlist removal was not logged. It is now.
- Scenario deletion left orphan bundles, bundle items and landed-cost rows. Deleting a scenario or a user now removes them.
- Results page: duty, freight and VAT are broken down on every Dubai card, each card has a plain-language explanation, and a warning shows if rates are missing.
- PDF: now wraps text, paginates, shows scenario details, rates used, explanations and vendor links.
- Landed-cost safeguards from Table 4.2: built-in fallback rates when a rate is missing, arithmetic input checks, and warnings on the dashboard, rates page and results page.
- Admin dashboard lists low-stock items.
- Seed rates are validated; rate type, effective date, negative, zero exchange rate and duty/VAT above 1 are rejected.
- Scraper: the delay now honours the robots.txt Crawl-delay, as described in 5.2.3.
- Dependencies are pinned (5.2.4); the secret key is no longer hard-coded (5.2.4); schema.sql now holds the unique source index and the other indexes (5.2.8, 5.2.13).
- Scenario forms pre-fill from the saved profile (hub, budget, form factor).

## Other bugs fixed
- A password-reset token could be sent as a session cookie and caused a 500; tokens now carry a type claim.
- CSRF comparison is constant-time; static files no longer open a database connection.
- Unvalidated input could cause 500 errors: hub, OS, storage, NaN/infinite or huge budgets, product vendor/category/OS, wishlist product id, user id, rule actions, CSV rows. All validated.
- Admin photo URL had no effect when a local image existed; it now replaces it.
- Several listings of one model: the cheapest in-stock listing per hub is used instead of the last one read.
- Listings with missing specs, NULL stock or zero price no longer crash or distort ranking.
- Rule editor shows valid JSON; catalogue page no longer fails on NULL stock.
- Added 405, 413 and 500 error pages; debug mode is off unless FLASK_DEBUG=1.

## Not changed (the report lists these as deviations)
Accessory bundles, scheduled/automatic backups, backup restore, two-factor authentication, emailed reset links, bcrypt (scrypt is used).

## Catalogue
A fresh database now loads 300 laptop listings from catalog_300.csv (generated estimates). run.bat / run.sh start the app in one step.
