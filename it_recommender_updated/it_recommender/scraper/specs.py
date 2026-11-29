import re

BRANDS = [
    "Apple", "Lenovo", "HP", "Dell", "ASUS", "Acer", "MSI", "Microsoft", "Samsung",
    "Huawei", "LG", "Razer", "Gigabyte", "Honor", "Xiaomi", "Infinix", "Alienware",
]

LAPTOP_WORDS = re.compile(
    r"laptop|notebook|macbook|thinkpad|ideapad|vivobook|zenbook|inspiron|latitude|probook|"
    r"elitebook|pavilion|aspire|swift|legion|predator|zephyrus|\btuf\b|yoga|surface|\bxps\b|"
    r"envy|omen|victus|thinkbook|\bgram\b|katana|prestige|stealth|expertbook|loq|nitro",
    re.I,
)

NOT_LAPTOP = re.compile(
    r"\b(bag|backpack|case|sleeve|charger|adapter|adaptor|stand|skin|cover|sticker|dock|"
    r"docking|cooler|cooling pad|protector|replacement|desk|monitor|tablet|ipad|"
    r"desktop|chromebook|renewed|refurbished|used)\b",
    re.I,
)

RAM_AFTER = re.compile(r"\s*(ddr|lpddr|ram\b|memory|unified|sdram)", re.I)
STORAGE_AFTER = re.compile(r"\s*(ssd|hdd|nvme|pcie|emmc|storage|m\.2|flash)", re.I)


def memory(text):
    ram = storage = None
    loose = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(TB|GB)\b", text, re.I):
        gb = float(m.group(1)) * (1024 if m.group(2).upper() == "TB" else 1)
        after = text[m.end(): m.end() + 14]
        before = text[max(0, m.start() - 10): m.start()].lower()
        # a unit right AFTER the number ("16GB RAM", "512GB SSD") is the most reliable signal,
        # so check it before a label BEFORE the number (otherwise "16GB RAM 512GB SSD" misreads 512GB as RAM)
        if re.search(r"(ram|memory)\s*:\s*$", before):          # explicit "RAM: 16GB"
            ram = ram or gb
        elif re.search(r"(ssd|storage)\s*:\s*$", before):      # explicit "Storage: 512GB"
            storage = storage or gb
        elif RAM_AFTER.match(after):
            ram = ram or gb
        elif STORAGE_AFTER.match(after):
            storage = storage or gb
        elif re.search(r"(ram|memory)\s*$", before):
            ram = ram or gb
        elif re.search(r"(ssd|storage)\s*$", before):
            storage = storage or gb
        else:
            loose.append(gb)
    for gb in loose:
        if gb >= 128 and storage is None:
            storage = gb
        elif gb <= 64 and ram is None:
            ram = gb
    return ram, storage


def screen(text):
    m = re.search(r"(\d{2}(?:\.\d{1,2})?)\s*(?:-\s*)?(?:inch(?:es)?|in\b|\"|\u201d|\u2033)", text, re.I)
    if not m:
        m = re.search(r"\b(1[1-8](?:\.\d)?)\b\s*(?:FHD|WUXGA|QHD|OLED|IPS|Retina|Display|WQXGA)", text, re.I)
    if m:
        v = float(m.group(1))
        if 10 <= v <= 19:
            return v
    return None


def cpu_tier(text):
    s = text.lower()
    if re.search(r"\bm[1-4]\b", s) or "apple m" in s:
        if re.search(r"\bm1\b", s) and not re.search(r"pro|max|ultra", s):
            return 4
        return 5
    if re.search(r"ultra 9|core 9|\bi9|ryzen 9|ryzen ai 9|snapdragon x elite", s):
        return 5
    if re.search(r"ultra 7|core 7|\bi7|ryzen 7|ryzen ai 7|snapdragon x plus", s):
        return 4
    if re.search(r"ultra 5|core 5|\bi5|ryzen 5|ryzen ai 5", s):
        return 3
    if re.search(r"ultra 3|core 3|\bi3|ryzen 3", s):
        return 2
    if re.search(r"celeron|pentium|athlon|\bn\d{3,4}\b", s):
        return 1
    return None


def battery(text):
    m = re.search(r"(\d{1,2})\s*\+?\s*(?:hours?|hrs?)\s*(?:of\s*)?battery", text, re.I) or re.search(
        r"battery[^.]{0,25}?(\d{1,2})\s*(?:hours?|hrs?)", text, re.I
    )
    return int(m.group(1)) if m else None


def battery_wh(text):
    m = re.search(r"(\d{2,3}(?:\.\d+)?)\s*-?\s*wh(?:r)?\b", text, re.I)
    if m:
        v = float(m.group(1))
        if 15 <= v <= 150:
            return v
    return None


def weight(text):
    m = re.search(r"(\d+(?:\.\d+)?)\s*kg\b", text, re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:lbs?|pounds)\b", text, re.I)
    return round(float(m.group(1)) * 0.4536, 2) if m else None


def os_name(text):
    s = text.lower()
    if re.search(r"macbook|macos|\bapple\b", s):
        return "macOS"
    if re.search(r"ubuntu|linux", s):
        return "Linux"
    return "Windows"


def brand(title):
    for b in BRANDS:
        if re.search(rf"\b{re.escape(b)}\b", title, re.I):
            return b
    return title.split()[0] if title.split() else "Unknown"


def clean_title(title, limit=60):
    base = re.split(r"\s[-\u2013|]\s|,|\(|\s\d+(?:\.\d+)?\s*(?:GB|TB)\b", title)[0].strip() or title.strip()
    base = re.sub(r"\s+", " ", base)
    if len(base) > limit:
        base = base[:limit].rsplit(" ", 1)[0]
    return base


def size_label(gb):
    return f"{int(gb / 1024)}TB" if gb >= 1024 and gb % 1024 == 0 else f"{int(gb)}GB"


def extract(title, text=""):
    if NOT_LAPTOP.search(title) or not LAPTOP_WORDS.search(title):
        return None
    blob = f"{title} {text}"
    ram, storage = memory(blob)
    if not ram or not storage:
        return None
    inferred = []
    scr = screen(blob)
    if scr is None:
        scr, _ = 15.6, inferred.append("screen_in")
    cpu = cpu_tier(blob)
    if cpu is None:
        cpu, _ = 2, inferred.append("cpu_tier")
    bat = battery(blob)
    if bat is None:
        bat, _ = 8, inferred.append("battery_hrs")
    wt = weight(blob)
    if wt is None:
        wt, _ = 1.8, inferred.append("weight_kg")
    specs = dict(
        model=f"{clean_title(title)} {size_label(ram)}/{size_label(storage)}",
        os=os_name(blob),
        ram_gb=int(ram),
        storage_gb=int(storage),
        battery_hrs=bat,
        weight_kg=wt,
        screen_in=scr,
        cpu_tier=cpu,
    )
    wh = battery_wh(blob)
    if wh:
        specs["battery_wh"] = wh
    if inferred:
        specs["inferred"] = inferred
    return specs
