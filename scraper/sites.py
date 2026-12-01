import json
import re
from dataclasses import dataclass
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup


@dataclass
class Listing:
    external_id: str
    title: str
    price: float
    currency: str
    url: str
    image_url: str = ""
    in_stock: bool = True
    description: str = ""


@dataclass
class Site:
    key: str
    vendor: str
    hub: str
    home: str
    currency: str
    search_url: object
    parse: object


def parse_price(text, default=None):
    if not text:
        return None, default
    t = text.replace("\xa0", " ")
    cur = default
    if re.search(r"AED|\u062f\.\u0625|Dhs", t, re.I):
        cur = "AED"
    elif re.search(r"USD|\$", t):
        cur = "USD"
    elif re.search(r"KES|KSh", t, re.I):
        cur = "KES"
    m = re.search(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", t)
    if not m:
        return None, cur
    return float(m.group(0).replace(",", "")), cur


def first_src(tag):
    if tag is None:
        return ""
    for attr in ("src", "data-src", "data-lazy-src", "data-original"):
        v = tag.get(attr)
        if v and not v.startswith("data:"):
            return v
    srcset = tag.get("srcset") or tag.get("data-srcset") or ""
    return srcset.split(",")[0].strip().split(" ")[0] if srcset else ""


def jsonld_products(soup):
    found = []

    def walk(node):
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = t if isinstance(t, list) else [t]
            if "Product" in types:
                found.append(node)
            for k in ("itemListElement", "item", "@graph", "mainEntity"):
                if k in node:
                    walk(node[k])

    for s in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(s.string or ""))
        except (ValueError, TypeError):
            continue
    return found


def offer_of(prod):
    o = prod.get("offers")
    if isinstance(o, list):
        o = o[0] if o else {}
    return o if isinstance(o, dict) else {}


def parse_microless(html, base, default_currency="AED"):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for p in jsonld_products(soup):
        o = offer_of(p)
        price, cur = parse_price(str(o.get("price", "")), o.get("priceCurrency") or default_currency)
        img = p.get("image")
        img = img[0] if isinstance(img, list) and img else img
        url = urljoin(base, o.get("url") or p.get("url") or "")
        ident = str(p.get("sku") or p.get("productID") or p.get("mpn") or url)
        if not (p.get("name") and price and url):
            continue
        avail = str(o.get("availability", "InStock"))
        out.append(
            Listing(ident, p["name"].strip(), price, cur, url, urljoin(base, img or ""), "OutOfStock" not in avail, p.get("description", "") or "")
        )
    if out:
        return out
    for card in soup.select("[data-product-id], .product-card, .product-item, li.product, div.product"):
        a = card.find("a", href=True)
        title_tag = card.select_one(".product-title, .product-name, h2, h3, h4") or a
        price_tag = card.select_one(".price, .product-price, [class*=price]")
        if not (a and title_tag and price_tag):
            continue
        price, cur = parse_price(price_tag.get_text(" ", strip=True), default_currency)
        if not price:
            continue
        url = urljoin(base, a["href"])
        ident = card.get("data-product-id") or card.get("data-id") or url
        text = card.get_text(" ", strip=True).lower()
        out.append(
            Listing(str(ident), title_tag.get_text(" ", strip=True), price, cur, url, urljoin(base, first_src(card.find("img"))), "out of stock" not in text)
        )
    return out


def parse_amazon(html, base, default_currency="AED"):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for d in soup.select('div[data-component-type="s-search-result"]'):
        asin = d.get("data-asin")
        h2 = d.select_one("h2")
        if not (asin and h2):
            continue
        a = h2.find("a", href=True) or d.find("a", href=True)
        price_tag = d.select_one(".a-price .a-offscreen")
        price, cur = parse_price(price_tag.get_text(strip=True) if price_tag else "", default_currency)
        if not price:
            continue
        src = first_src(d.select_one("img.s-image"))
        src = re.sub(r"\._[^/]*_\.(jpg|jpeg|png)$", r"._AC_SL500_.\1", src)
        url = urljoin(base, f"/dp/{asin}")
        out.append(Listing(asin, h2.get_text(" ", strip=True), price, cur, url, src, True))
    return out


def parse_newegg(html, base, default_currency="USD"):
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for d in soup.select("div.item-cell"):
        a = d.select_one("a.item-title")
        if not a or not a.get("href"):
            continue
        href = urljoin(base, a["href"])
        m = re.search(r"/p/([0-9A-Za-z\-]+)", href)
        ident = m.group(1) if m else href
        strong = d.select_one("li.price-current strong")
        sup = d.select_one("li.price-current sup")
        if not strong:
            continue
        txt = "$" + strong.get_text(strip=True) + (sup.get_text(strip=True) if sup else "")
        price, cur = parse_price(txt, default_currency)
        if not price:
            continue
        promo = d.select_one(".item-promo")
        oos = bool(promo and "out of stock" in promo.get_text(" ", strip=True).lower())
        out.append(Listing(ident, a.get_text(" ", strip=True), price, cur, href.split("?")[0], urljoin(base, first_src(d.select_one(".item-img img"))), not oos))
    return out


SITES = {
    "microless": Site(
        "microless", "Microless", "Dubai", "https://www.microless.com", "AED",
        lambda q, p: f"https://www.microless.com/search/?query={quote_plus(q)}&page={p}", parse_microless,
    ),
    "amazon": Site(
        "amazon", "Amazon.ae", "Dubai", "https://www.amazon.ae", "AED",
        lambda q, p: f"https://www.amazon.ae/s?k={quote_plus(q)}&page={p}", parse_amazon,
    ),
    "newegg": Site(
        "newegg", "Newegg (US import)", "Dubai", "https://www.newegg.com", "USD",
        lambda q, p: f"https://www.newegg.com/p/pl?d={quote_plus(q)}&page={p}", parse_newegg,
    ),
}
