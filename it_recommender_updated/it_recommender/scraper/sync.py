import argparse
import json

import requests

from db import DB, audit, init_db

from . import config, images, specs
from .http import Blocked, Disallowed, Fetcher
from .sites import SITES


def to_aed(price, currency):
    if currency == "AED":
        return round(price, 2)
    if currency == "USD":
        return round(price * config.USD_AED, 2)
    return None


def vendor_id(db, site):
    row = db.q("SELECT vendor_id FROM vendor WHERE name=?", (site.vendor,), one=True)
    if row:
        return row["vendor_id"]
    return db.q(
        "INSERT INTO vendor (name,hub,purchase_url) VALUES (?,?,?) RETURNING vendor_id",
        (site.vendor, site.hub, site.home),
    )[0]["vendor_id"]


def upsert(db, fetcher, site, vid, category, item, stats):
    price = to_aed(item.price, item.currency or site.currency)
    if not price or price <= 0:
        stats["skipped"] += 1
        return
    if category == "Laptop":
        sp = specs.extract(item.title, item.description)
        if sp is None:
            stats["skipped"] += 1
            return
    else:
        sp = dict(model=specs.clean_title(item.title))
    stock = config.IN_STOCK_QTY if item.in_stock else 0
    row = db.q(
        "SELECT product_id, image_url FROM product WHERE source=? AND external_id=?",
        (site.key, item.external_id),
        one=True,
    )
    local_img = None
    if not row or not row["image_url"]:
        local_img = images.save(fetcher, item.image_url, site.key) if config.DOWNLOAD_IMAGES else None
        if local_img:
            stats["images"] += 1
    if row:
        pid = row["product_id"]
        db.q(
            "UPDATE product SET stock_qty=?, source_url=?, last_synced=CURRENT_TIMESTAMP, "
            "image_url=COALESCE(?, image_url), image_src=COALESCE(?, image_src) WHERE product_id=?",
            (stock, item.url, local_img, item.image_url or None, pid),
        )
        stats["updated"] += 1
    else:
        pid = db.q(
            "INSERT INTO product (vendor_id,category,brand,specs,stock_qty,image_url,image_src,source,source_url,external_id,last_synced) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP) RETURNING product_id",
            (
                vid, category, specs.brand(item.title), json.dumps(sp), stock, local_img,
                item.image_url or None, site.key, item.url, item.external_id,
            ),
        )[0]["product_id"]
        stats["new"] += 1
    last = db.q(
        "SELECT price, currency FROM price_log WHERE product_id=? ORDER BY logged_at DESC, price_id DESC LIMIT 1",
        (pid,),
        one=True,
    )
    if not last or last["currency"] != "AED" or abs(last["price"] - price) > 0.005:
        db.q("INSERT INTO price_log (product_id,price,currency) VALUES (?,?,?)", (pid, price, "AED"))
        if last:
            stats["price_changes"] += 1
    db.commit()


def scrape_site(db, fetcher, site, categories, pages, limit, log, stats):
    vid = vendor_id(db, site)
    db.commit()
    seen = 0
    for category in categories:
        for query in config.QUERIES[category]:
            for page in range(1, pages + 1):
                url = site.search_url(query, page)
                try:
                    html = fetcher.get_html(url)
                except Disallowed:
                    log(f"{site.key}: robots.txt does not allow {url}; skipping site")
                    stats["errors"].append(f"{site.key}: disallowed by robots.txt")
                    return
                except Blocked as e:
                    log(f"{site.key}: blocked ({e}); stopping this site")
                    stats["errors"].append(f"{site.key}: blocked")
                    return
                except requests.RequestException as e:
                    log(f"{site.key}: request failed ({e}); next query")
                    stats["errors"].append(f"{site.key}: {type(e).__name__}")
                    break
                items = site.parse(html, url)
                log(f"{site.key}: {query!r} page {page}: {len(items)} listings")
                if not items:
                    break
                for item in items:
                    if seen >= limit:
                        return
                    seen += 1
                    try:
                        upsert(db, fetcher, site, vid, category, item, stats)
                    except Exception as e:
                        db.rollback()
                        stats["errors"].append(f"{site.key}: {type(e).__name__}: {e}")


def run(site_keys=None, categories=None, pages=None, limit=None, log=print, fetcher=None):
    init_db()
    db = DB()
    fetcher = fetcher or Fetcher()
    stats = dict(new=0, updated=0, price_changes=0, images=0, skipped=0, errors=[])
    try:
        for key in site_keys or config.DEFAULT_SITES:
            if key not in SITES:
                log(f"unknown site {key}")
                continue
            scrape_site(
                db, fetcher, SITES[key], categories or ["Laptop"],
                pages or config.DEFAULT_PAGES, limit or config.DEFAULT_LIMIT, log, stats,
            )
        audit(db, None, f"sync: {stats['new']} new, {stats['updated']} upd, {stats['price_changes']} price")
        db.commit()
    finally:
        db.close()
    log(
        f"done: {stats['new']} new, {stats['updated']} updated, {stats['price_changes']} price changes, "
        f"{stats['images']} images, {stats['skipped']} skipped, {len(stats['errors'])} errors"
    )
    return stats


def main():
    ap = argparse.ArgumentParser(prog="python -m scraper.sync")
    ap.add_argument("--sites", nargs="+", choices=sorted(SITES), default=config.DEFAULT_SITES)
    ap.add_argument("--category", nargs="+", choices=sorted(config.QUERIES), default=["Laptop"])
    ap.add_argument("--pages", type=int, default=config.DEFAULT_PAGES)
    ap.add_argument("--limit", type=int, default=config.DEFAULT_LIMIT)
    a = ap.parse_args()
    run(a.sites, a.category, a.pages, a.limit)


if __name__ == "__main__":
    main()
