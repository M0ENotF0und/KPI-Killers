import csv, random, sys

random.seed(2026)

SERIES = [
    ("Lenovo", "IdeaPad Slim 3", "Windows", 1.6, 15.6, (1, 3), 38000),
    ("Lenovo", "IdeaPad 5", "Windows", 1.6, 14, (2, 4), 62000),
    ("Lenovo", "ThinkPad E14", "Windows", 1.6, 14, (2, 4), 78000),
    ("Lenovo", "ThinkPad T14", "Windows", 1.4, 14, (3, 5), 125000),
    ("Lenovo", "LOQ 15", "Windows", 2.4, 15.6, (3, 5), 105000),
    ("HP", "250 G9", "Windows", 1.7, 15.6, (1, 3), 40000),
    ("HP", "Pavilion 15", "Windows", 1.7, 15.6, (2, 4), 66000),
    ("HP", "ProBook 450", "Windows", 1.8, 15.6, (2, 4), 85000),
    ("HP", "EliteBook 840", "Windows", 1.4, 14, (3, 5), 135000),
    ("HP", "Victus 16", "Windows", 2.3, 16, (3, 5), 110000),
    ("Dell", "Inspiron 15", "Windows", 1.8, 15.6, (2, 4), 60000),
    ("Dell", "Latitude 5440", "Windows", 1.5, 14, (2, 4), 110000),
    ("Dell", "Vostro 3520", "Windows", 1.9, 15.6, (1, 3), 55000),
    ("Dell", "XPS 13", "Windows", 1.2, 13.4, (4, 5), 170000),
    ("Dell", "XPS 13 Developer Edition", "Linux", 1.2, 13.4, (4, 5), 180000),
    ("ASUS", "Vivobook 15", "Windows", 1.7, 15.6, (2, 4), 56000),
    ("ASUS", "Zenbook 14", "Windows", 1.3, 14, (3, 5), 120000),
    ("ASUS", "TUF Gaming F15", "Windows", 2.3, 15.6, (3, 5), 115000),
    ("ASUS", "ROG Strix G16", "Windows", 2.5, 16, (4, 5), 185000),
    ("Acer", "Aspire 3", "Windows", 1.8, 15.6, (1, 3), 36000),
    ("Acer", "Aspire 5", "Windows", 1.7, 15.6, (2, 4), 58000),
    ("Acer", "Swift Go 14", "Windows", 1.3, 14, (3, 5), 100000),
    ("Acer", "Nitro V 15", "Windows", 2.1, 15.6, (3, 5), 108000),
    ("Apple", "MacBook Air M1", "macOS", 1.3, 13.3, (4, 4), 98000),
    ("Apple", "MacBook Air M2", "macOS", 1.2, 13.6, (5, 5), 140000),
    ("Apple", "MacBook Pro 14 M3", "macOS", 1.6, 14.2, (5, 5), 255000),
    ("MSI", "Modern 14", "Windows", 1.4, 14, (2, 4), 62000),
    ("MSI", "Thin GF63", "Windows", 1.9, 15.6, (3, 4), 98000),
    ("Microsoft", "Surface Laptop 5", "Windows", 1.3, 13.5, (3, 5), 160000),
    ("Samsung", "Galaxy Book3", "Windows", 1.6, 15.6, (3, 4), 95000),
    ("Huawei", "MateBook D 15", "Windows", 1.6, 15.6, (2, 4), 70000),
]

CPU = {1: "Celeron N4500", 2: "Core i3", 3: "Core i5", 4: "Core i7", 5: "Core i9"}
RAM_BY_TIER = {1: (4, 8), 2: (8, 8, 16), 3: (8, 16, 16), 4: (16, 16, 32), 5: (16, 32, 32)}
STORAGE = (256, 512, 512, 1024)

LOCAL_VENDORS = (1, 2)
DUBAI_VENDORS = (3, 4)
FX = 35.2
LANDED_FACTOR = 1.045 * 1.16

def build(total=300):
    models = {}
    attempts = 0
    while len(models) < total // 2 and attempts < 20000:
        attempts += 1
        brand, series, os_, wt, scr, (lo, hi), base = random.choice(SERIES)
        tier = 4 if os_ == "macOS" and "M1" in series else random.randint(lo, hi)
        ram = 8 if os_ == "macOS" and "M1" in series else random.choice(RAM_BY_TIER[tier])
        if os_ == "macOS" and "M1" not in series:
            ram = random.choice((8, 16, 24))
        storage = random.choice(STORAGE)
        gen = random.choice(("", " Gen 2", " Gen 3", " 2024", " 2025"))
        model = f"{brand} {series}{gen} {ram}/{storage}GB"
        if model in models:
            continue
        price = base * (1 + (tier - lo) * 0.10) * (1 + (ram - 8) * 0.012) * (1 + (storage - 256) / 256 * 0.045)
        price *= random.uniform(0.94, 1.08)
        battery = max(5, min(20, int(round(random.gauss(10 if os_ != "macOS" else 15, 2)))))
        weight = round(wt + random.uniform(-0.1, 0.15), 2)
        models[model] = dict(brand=brand, model=model, os=os_, ram_gb=ram, storage_gb=storage, battery_hrs=battery,
                             weight_kg=weight, screen_in=scr, cpu_tier=tier, price=round(price / 500) * 500)
    rows = []
    for i, m in enumerate(models.values()):
        local_stock = random.choice((0, 2, 3, 5, 8, 12, 20, 35))
        dubai_stock = random.choice((3, 5, 10, 15, 25, 40))
        rows.append(dict(m, vendor_id=LOCAL_VENDORS[i % 2], category="Laptop", stock=local_stock, price=m["price"]))
        dubai_aed = m["price"] / (FX * LANDED_FACTOR) * random.uniform(0.82, 1.12)
        rows.append(dict(m, vendor_id=DUBAI_VENDORS[i % 2], category="Laptop", stock=dubai_stock, price=round(dubai_aed / 10) * 10))
    return rows[:total]

def main(path="catalog_300.csv"):
    rows = build()
    cols = ["vendor_id", "category", "brand", "model", "os", "ram_gb", "storage_gb", "battery_hrs", "weight_kg", "screen_in", "cpu_tier", "price", "stock"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in cols})
    print(f"{len(rows)} rows, {len({r['model'] for r in rows})} models -> {path}")

if __name__ == "__main__":
    main(*sys.argv[1:])
