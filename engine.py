from datetime import date
import math
from db import jl

TOP_N = 9

DEFAULT_PARAMS = {"fx_aed_kes": 35.2, "duty": 0.045, "vat": 0.16, "freight": 3500.0}
PARAM_TYPES = tuple(DEFAULT_PARAMS)

def params(db):
    d = {}
    for r in db.q("SELECT * FROM cost_parameter WHERE effective_date <= ? ORDER BY effective_date, param_id", (date.today().isoformat(),)):
        if r["type"] in DEFAULT_PARAMS and r["value"] is not None and r["value"] >= 0:
            d[r["type"]] = dict(r, fallback=False)
    for t, v in DEFAULT_PARAMS.items():
        if t not in d or (t == "fx_aed_kes" and d[t]["value"] <= 0):
            d[t] = dict(param_id=None, type=t, value=v, effective_date=None, fallback=True)
    return d

def missing_params(p):
    return [t for t in PARAM_TYPES if p[t].get("fallback")]

def _num(v, name):
    if v is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
        raise ValueError(f"{name} must be a non-negative number")
    return v

def landed(aed, p):
    aed = _num(aed, "price")
    fx = _num(p["fx_aed_kes"]["value"], "exchange rate")
    duty_rate = _num(p["duty"]["value"], "duty rate")
    vat_rate = _num(p["vat"]["value"], "VAT rate")
    freight = _num(p["freight"]["value"], "freight")
    base = aed * fx
    duty = base * duty_rate
    vat = (base + duty + freight) * vat_rate
    return dict(base=round(base, 2), duty=round(duty, 2), freight=round(freight, 2), vat=round(vat, 2), total=round(base + duty + freight + vat, 2))

def usable(s):
    if not isinstance(s, dict) or not s.get("model"):
        return False
    try:
        return all(float(s.get(k) or 0) > 0 for k in ("ram_gb", "storage_gb", "cpu_tier"))
    except (TypeError, ValueError):
        return False

def spec(s, k, default=0):
    try:
        return float(s.get(k)) if s.get(k) is not None else default
    except (TypeError, ValueError):
        return default

def perf_score(s):
    return spec(s, "ram_gb") * 2 + spec(s, "storage_gb") / 64 + spec(s, "battery_hrs") * 1.5 + spec(s, "cpu_tier") * 3

def models(db, p):
    rows = db.q("""SELECT pr.product_id, pr.brand, pr.specs, pr.stock_qty, COALESCE(pr.image_url, pr.image_src) AS image_url, pr.source_url, v.hub, v.name AS vendor, v.purchase_url,
        (SELECT price FROM price_log WHERE product_id=pr.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS price,
        (SELECT currency FROM price_log WHERE product_id=pr.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS currency
        FROM product pr JOIN vendor v ON v.vendor_id=pr.vendor_id WHERE pr.category='Laptop' ORDER BY pr.product_id""")
    out = {}
    fx = p["fx_aed_kes"]["value"]
    for r in rows:
        if r["price"] is None or r["price"] < 0:
            continue
        s = jl(r["specs"])
        if not usable(s):
            continue
        m = out.setdefault(s["model"], dict(name=s["model"], brand=r["brand"], specs=s, local=None, dubai=None, image=None))
        if r["image_url"] and not m["image"]:
            m["image"] = r["image_url"]
        stock = r["stock_qty"] or 0
        url = r["source_url"] or r["purchase_url"]
        if r["hub"] == "Local":
            cur = r["price"] if r["currency"] == "KES" else r["price"] * fx
            cand = dict(product_id=r["product_id"], total=round(cur, 2), stock=stock, vendor=r["vendor"], url=url)
            key = "local"
        else:
            aed = r["price"] if r["currency"] == "AED" else r["price"] / fx
            cand = dict(product_id=r["product_id"], stock=stock, vendor=r["vendor"], url=url, aed=aed, **landed(aed, p))
            key = "dubai"
        cur_best = m[key]
        if cur_best is None or (cand["stock"] <= 0, cand["total"]) < (cur_best["stock"] <= 0, cur_best["total"]):
            m[key] = cand
    return out

def rule_mins(db, ctx):
    mins = {"min_ram": 0, "min_storage_gb": 0}
    hit = []
    for r in db.q("SELECT * FROM rule WHERE is_active = TRUE"):
        cond = jl(r["condition"]) or {}
        act = jl(r["action"]) or {}
        if cond and all(k in ctx and (ctx[k] in v if isinstance(v, list) else ctx[k] == v) for k, v in cond.items()):
            hit.append(r["rule_id"])
            for k in mins:
                try:
                    mins[k] = max(mins[k], float(act.get(k, 0)))
                except (TypeError, ValueError):
                    pass
    return mins, hit

def ergonomic_bonus(s, ergonomics):
    bonus = 0
    if "Light weight" in ergonomics and 0 < spec(s, "weight_kg") <= 1.5:
        bonus += 4
    if "Big screen" in ergonomics and spec(s, "screen_in") >= 15:
        bonus += 4
    if "Long battery" in ergonomics and spec(s, "battery_hrs") >= 12:
        bonus += 4
    return bonus

def recommend(db, ctx, unit_budget, os_pref, storage_gb, hub="Any", qty=1, ergonomics=()):
    p = params(db)
    mins, _ = rule_mins(db, ctx)
    res = []
    if unit_budget is None or not math.isfinite(unit_budget) or unit_budget <= 0 or qty < 1:
        return res, p
    for m in models(db, p).values():
        s = m["specs"]
        if os_pref not in ("", "No pref.", None) and s.get("os") != os_pref:
            continue
        if spec(s, "storage_gb") < max(storage_gb, mins["min_storage_gb"]) or spec(s, "ram_gb") < mins["min_ram"]:
            continue
        opts = [(k, m[k]) for k in ("local", "dubai") if m[k] and m[k]["stock"] >= qty and hub in ("Any", k.capitalize())]
        if not opts:
            continue
        best_k, best = min(opts, key=lambda o: o[1]["total"])
        if best["total"] <= 0 or best["total"] > unit_budget:
            continue
        perf = perf_score(s) + ergonomic_bonus(s, ergonomics)
        res.append(dict(model=m, best_k=best_k, unit=best["total"], score=min(round(perf / (best["total"] / 10000), 2), 999.99)))
    res.sort(key=lambda r: -r["score"])
    return res[:TOP_N], p

def explain(m):
    s = m["specs"]
    lines = [f"{int(spec(s, 'ram_gb'))} GB RAM, {int(spec(s, 'storage_gb'))} GB storage, CPU tier {int(spec(s, 'cpu_tier'))}, {int(spec(s, 'battery_hrs'))} h battery (performance {perf_score(s):.1f})"]
    l, d = m.get("local"), m.get("dubai")
    if l and d:
        diff = l["total"] - d["total"]
        if diff > 0:
            lines.append(f"Importing from Dubai is cheaper by KES {diff:,.0f} ({diff / l['total'] * 100:.0f}%) after duty, freight and VAT")
        elif diff < 0:
            lines.append(f"Buying locally is cheaper by KES {-diff:,.0f} than the Dubai landed cost")
        else:
            lines.append("Local and Dubai landed costs are the same")
    elif l:
        lines.append("Only a local listing is available")
    elif d:
        lines.append("Only a Dubai listing is available")
    return lines

def save_scenario(db, user_id, budget_total, os_pref, storage_pref, summary, results, params_, qty):
    sid = db.q("INSERT INTO scenario (user_id,budget_cap_kes,brand_os_pref,storage_pref,is_saved) VALUES (?,?,?,?,FALSE) RETURNING scenario_id",
               (user_id, budget_total, os_pref, storage_pref))[0]["scenario_id"]
    db.q("INSERT INTO search_history (user_id,query_summary) VALUES (?,?)", (user_id, summary))
    for rank, r in enumerate(results, 1):
        m = r["model"]
        bid = db.q("INSERT INTO bundle (bundle_type,name,total_price_kes) VALUES (?,?,?) RETURNING bundle_id",
                   ("laptop", m["name"], round(r["unit"] * qty, 2)))[0]["bundle_id"]
        rid = db.q("INSERT INTO recommendation (scenario_id,bundle_id,rank,value_score) VALUES (?,?,?,?) RETURNING rec_id", (sid, bid, rank, r["score"]))[0]["rec_id"]
        for k in ("local", "dubai"):
            if not m[k]:
                continue
            iid = db.q("INSERT INTO bundle_item (bundle_id,product_id,qty) VALUES (?,?,?) RETURNING item_id", (bid, m[k]["product_id"], qty))[0]["item_id"]
            if k == "dubai":
                d = m[k]
                db.q("INSERT INTO landed_cost (rec_id,item_id,param_id,duty,freight,vat,total_kes) VALUES (?,?,?,?,?,?,?)",
                     (rid, iid, params_["duty"]["param_id"], d["duty"], d["freight"], d["vat"], d["total"]))
    return sid

def purge_scenarios(db, cond, args=()):
    ids = f"SELECT scenario_id FROM scenario WHERE {cond}"
    db.q(f"DELETE FROM bundle WHERE bundle_id IN (SELECT bundle_id FROM recommendation WHERE scenario_id IN ({ids}))", args)
    db.q(f"DELETE FROM scenario WHERE {cond}", args)

def featured(db, n=3):
    p = params(db)
    out = []
    for m in models(db, p).values():
        opts = [(k, m[k]) for k in ("local", "dubai") if m[k] and m[k]["stock"] > 0 and m[k]["total"] > 0]
        if not opts:
            continue
        k, best = min(opts, key=lambda o: o[1]["total"])
        out.append(dict(model=m, best_k=k, unit=best["total"], score=perf_score(m["specs"]) / (best["total"] / 10000)))
    out.sort(key=lambda r: (r["model"]["image"] is None, -r["score"]))
    return out[:n]

def catalogue_stats(db):
    one = lambda sql: db.q(sql, one=True)["n"]
    return dict(laptops=one("SELECT COUNT(*) n FROM product WHERE category='Laptop'"),
                vendors=one("SELECT COUNT(*) n FROM vendor"),
                live=one("SELECT COUNT(*) n FROM product WHERE source IS NOT NULL"),
                synced=(db.q("SELECT MAX(last_synced) s FROM product", one=True) or {}).get("s"))
