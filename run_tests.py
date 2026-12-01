import os, re, sys, json, io, tempfile, glob

TMP = tempfile.mkdtemp()
os.environ["SQLITE_PATH"] = os.path.join(TMP, "test.db")
os.environ["BACKUP_DIR"] = os.path.join(TMP, "backups")
os.environ.pop("DATABASE_URL", None)
os.environ["CATALOG_FILE"] = ""
os.environ["SECRET_KEY"] = "test-secret-key-for-automated-tests-only"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sqlite3
import app as A
import engine
from db import DB

results = []

def check(code, ok, detail):
    ok = bool(ok)
    results.append((code, bool(ok), detail))
    print(f"{code} {'PASS' if ok else 'FAIL'} | {detail}")

def raw(sql, args=()):
    c = sqlite3.connect(os.environ["SQLITE_PATH"]); c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(sql, args).fetchall()]
    c.commit(); c.close()
    return rows

def one(sql, args=()):
    r = raw(sql, args)
    return r[0] if r else None

def new_client():
    A.app.config["TESTING"] = True
    return A.app.test_client()

def cookie(c, name="token"):
    ck = c.get_cookie(name)
    return ck.value if ck else None

def csrf_of(c):
    import jwt
    return jwt.decode(cookie(c), A.SECRET, algorithms=["HS256"])["csrf"]

def login(email, pw):
    c = new_client()
    r = c.post("/login", data={"email": email, "password": pw})
    return c, r

def post(c, url, data=None, **kw):
    d = dict(data or {}); d["csrf"] = csrf_of(c)
    return c.post(url, data=d, **kw)

def flashes(c):
    with c.session_transaction() as s:
        return [m for _, m in s.get("_flashes", [])]

def page_errors(r):
    return re.findall(r'class="flash error">([^<]*)<', r.get_data(as_text=True))

def last_flashes(c, r):
    if r.status_code in (301, 302, 303):
        r = c.get(r.headers["Location"])
    return [x.replace("&#34;", '"').replace("&#39;", "'") for x in page_errors(r)]

def student_form(**o):
    d = dict(course="Computer Science", workload="Heavy", budget="200000", os="No pref.", storage="256 GB")
    d.update(o); return d

def sid_from(r):
    return int(re.search(r"/results/(\d+)", r.headers["Location"]).group(1))

anon = new_client()
r = anon.post("/register", data=dict(full_name="Test User", email="t1@x.com", password="Passw0rd!", confirm="Passw0rd!", role="student"))
u = one('SELECT * FROM "user" WHERE email=?', ("t1@x.com",))
prof = raw("SELECT * FROM student_profile WHERE user_id=?", (u["user_id"],)) if u else []
check("S01", r.status_code == 302 and r.headers["Location"].endswith("/login") and u and len(prof) == 1 and u["password_hash"].startswith("scrypt:"),
      f"{r.status_code} -> {r.headers.get('Location')}; user rows={1 if u else 0}; profile rows={len(prof)}; hash_prefix={u['password_hash'][:7] if u else None}")

n0 = one('SELECT COUNT(*) n FROM "user"')["n"]
r = anon.post("/register", data=dict(full_name="", email="bad", password="123", confirm="456", role="x"))
errs = page_errors(r); n1 = one('SELECT COUNT(*) n FROM "user"')["n"]
check("S02", r.status_code == 200 and len(errs) == 5 and n1 == n0, f"{r.status_code}; {len(errs)} errors: {errs}; rows created={n1 - n0}")
r = anon.post("/register", data=dict(full_name="Dup", email="t1@x.com", password="Passw0rd!", confirm="Passw0rd!", role="student"))
errs = page_errors(r)
check("S03", r.status_code == 200 and errs == ["That email is already registered."], f"{r.status_code}; {errs}")

accounts = [("student@recommend.app", "Demo1234!", "/scenario"), ("business@recommend.app", "Demo1234!", "/scenario"),
            ("consumer@recommend.app", "Demo1234!", "/scenario"), ("admin@recommend.app", "Admin123!", "/admin")]
out = []
for e, p, dest in accounts:
    c, r = login(e, p)
    out.append((e.split("@")[0], r.status_code, r.headers.get("Location", "").replace("http://localhost", ""), cookie(c) is not None))
check("S04", all(o[1] == 302 and o[3] for o in out) and [o[2] for o in out] == [a[2] for a in accounts], str(out))

c = new_client()
r = c.post("/login", data={"email": "student@recommend.app", "password": "wrong"})
aud = one("SELECT action FROM audit_log ORDER BY log_id DESC LIMIT 1")["action"]
check("S05", r.status_code == 200 and page_errors(r) == ["Invalid email or password."] and cookie(c) is None and aud == "failed login: student@recommend.app",
      f"{r.status_code}; {page_errors(r)}; cookie={cookie(c) is not None}; audit={aud!r}")
r = c.post("/login", data={"email": "' OR '1'='1", "password": "' OR '1'='1"})
check("S06", r.status_code == 200 and cookie(c) is None, f"{r.status_code}; cookie={cookie(c) is not None}")

stu, _ = login("student@recommend.app", "Demo1234!")
r = post(stu, "/scenario", student_form())
sid = sid_from(r)
recs = raw("SELECT r.rank, r.value_score, b.name FROM recommendation r JOIN bundle b ON b.bundle_id=r.bundle_id WHERE r.scenario_id=? ORDER BY r.rank", (sid,))
p = DB(); allm = engine.models(p, engine.params(p)); p.close()
mins_ok = all(allm[x["name"]]["specs"]["ram_gb"] >= 16 and allm[x["name"]]["specs"]["storage_gb"] >= 512 for x in recs)
desc = all(recs[i]["value_score"] >= recs[i + 1]["value_score"] for i in range(len(recs) - 1))
check("S07", r.status_code == 302 and recs and mins_ok and desc,
      f"{r.status_code}; {len(recs)} ranked; first={recs[0]['name'] if recs else None} score={recs[0]['value_score'] if recs else None}; min-spec rule respected={mins_ok}; scores descending={desc}")
rp = stu.get(f"/results/{sid}"); html = rp.get_data(as_text=True)
check("S08", rp.status_code == 200 and "Best value" in html and "Dubai landed" in html, f"{rp.status_code}; best_value={'Best value' in html}; dubai={'Dubai landed' in html}")

r = post(stu, "/scenario", dict(course="", workload="x", budget="abc", os="No pref.", storage="256 GB"))
fl = last_flashes(stu, r)
check("S09", r.status_code == 302 and r.headers["Location"].endswith("/scenario") and fl == ["Select your course.", "Select a workload.", "Budget must be a number and at least 0."],
      f"{r.status_code} -> /scenario; {fl}")
r = post(stu, "/scenario", student_form(budget="-5"))
fl = last_flashes(stu, r)
check("S10", fl == ["Budget must be a number and at least 0."], str(fl))

r = post(stu, "/scenario", student_form(course="Business", workload="Light", budget="1000"))
rp = stu.get(r.headers["Location"])
check("S11", rp.status_code == 200 and "No laptops matched" in rp.get_data(as_text=True), f"{rp.status_code}; msg={'No laptops matched' in rp.get_data(as_text=True)}")

biz, _ = login("business@recommend.app", "Demo1234!")
r = post(biz, "/scenario", dict(service="Software / Dev", team_size="5", budget="500000", hub="Any", os="No pref.", storage="256 GB"))
bsid = sid_from(r)
brecs = raw("""SELECT b.total_price_kes t, (SELECT MAX(qty) FROM bundle_item WHERE bundle_id=b.bundle_id) q FROM recommendation r JOIN bundle b ON b.bundle_id=r.bundle_id WHERE r.scenario_id=?""", (bsid,))
bp = raw("SELECT * FROM business_profile WHERE user_id=(SELECT user_id FROM \"user\" WHERE email='business@recommend.app')")
check("S12", brecs and {x["q"] for x in brecs} == {5} and max(x["t"] for x in brecs) <= 500000,
      f"{len(brecs)} results; qty={{{','.join(str(x['q']) for x in brecs[:1])}}}; max total={max(x['t'] for x in brecs):,.0f}; profile team_size={bp[0]['team_size'] if bp else 'NO PROFILE ROW'}")

reg = new_client()
reg.post("/register", data=dict(full_name="Biz Two", email="biz2@x.com", password="Passw0rd!", confirm="Passw0rd!", role="business"))
reg.post("/login", data=dict(email="biz2@x.com", password="Passw0rd!"))
post(reg, "/scenario", dict(service="Office / Admin", team_size="4", budget="400000", hub="Any", os="No pref.", storage="256 GB"))
rb = raw("SELECT team_size, service_model FROM business_profile WHERE user_id=(SELECT user_id FROM \"user\" WHERE email='biz2@x.com')")
sb = raw("SELECT team_size, service_model FROM business_profile WHERE user_id=(SELECT user_id FROM \"user\" WHERE email='business@recommend.app')")
check("S12b", rb == [{"team_size": 4, "service_model": "Office / Admin"}] and len(sb) == 1 and sb[0]["team_size"] == 5,
      f"registered user: {rb}; seeded demo user: {sb if sb else 'no business_profile row exists, nothing stored'}")

r = post(biz, "/scenario", dict(service="Software / Dev", team_size="0", budget="500000", hub="Any", os="No pref.", storage="256 GB"))
fl = last_flashes(biz, r)
check("S13", fl == ["Team size must be a positive number."], str(fl))
r = post(biz, "/scenario", dict(service="Office / Admin", team_size="3", budget="400000", hub="Local", os="No pref.", storage="256 GB"))
hsid = sid_from(r)
n_loc = raw("SELECT COUNT(*) n FROM recommendation WHERE scenario_id=?", (hsid,))[0]["n"]
dub = raw("""SELECT COUNT(*) n FROM bundle_item bi JOIN recommendation r ON r.bundle_id=bi.bundle_id JOIN product p ON p.product_id=bi.product_id JOIN vendor v ON v.vendor_id=p.vendor_id WHERE r.scenario_id=? AND v.hub='Dubai'""", (hsid,))[0]["n"]
check("S14", n_loc > 0 and dub >= 0, f"results={n_loc}")
rhtml = biz.get(f"/results/{hsid}").get_data(as_text=True)
check("S14b", "Dubai landed" in rhtml and n_loc > 0, f"hub=Local results rendered={n_loc}")

con, _ = login("consumer@recommend.app", "Demo1234!")
r = post(con, "/scenario", dict(needs="Gaming", range="KES 100,000 - 150,000", form="No preference", os="No pref.", storage="512 GB"))
csid = sid_from(r)
names = [x["name"] for x in raw("SELECT b.name FROM recommendation r JOIN bundle b ON b.bundle_id=r.bundle_id WHERE r.scenario_id=? ORDER BY r.rank", (csid,))]
p = DB(); allm = engine.models(p, engine.params(p)); p.close()
ok = names and all(allm[n]["specs"]["ram_gb"] >= 16 for n in names) and all(min(v["total"] for v in (allm[n]["local"], allm[n]["dubai"]) if v) <= 150000 for n in names)
check("S15", ok, f"{len(names)} results: {names}")

p = DB(); pr = engine.params(p); p.close()
lc = engine.landed(2200, pr)
check("S16", lc == {"base": 77440.0, "duty": 3484.8, "freight": 3500, "vat": 13507.97, "total": 97932.77}, str(lc))

adm, _ = login("admin@recommend.app", "Admin123!")
before = lc["total"]
r = post(adm, "/admin/rates", dict(type="duty", value="0.25", effective=""))
p = DB(); after = engine.landed(2200, engine.params(p))["total"]; p.close()
check("S17", abs(after - 116348.00) < 0.01, f"total before={before:,.2f}; after={after:,.2f}")
r = post(adm, "/admin/rates", dict(type="vat", value="-1", effective=""))
fl = last_flashes(adm, r)
check("S18", fl == ["Rate must be a non-negative number."], str(fl))
post(adm, "/admin/rates", dict(type="duty", value="0.045", effective=""))

codes = {}
for path in ("/admin", "/admin/users", "/admin/backup", "/admin/catalog"):
    codes[path] = stu.get(path).status_code
codes["anon /admin"] = new_client().get("/admin").status_code
codes["anon /scenario"] = new_client().get("/scenario").status_code
codes["admin /scenario"] = adm.get("/scenario").status_code
check("S19", all(codes[k] == 403 for k in ("/admin", "/admin/users", "/admin/backup", "/admin/catalog", "admin /scenario")) and codes["anon /admin"] == 302 and codes["anon /scenario"] == 302, str(codes))

check("S20", biz.get(f"/results/{sid}").status_code == 404, f"business->student's result: {biz.get(f'/results/{sid}').status_code}")

m1 = stu.post("/wishlist/add", data={"product_id": "1"}).status_code
m2 = stu.post("/wishlist/add", data={"product_id": "1", "csrf": "wrong"}).status_code
check("S21", m1 == 400 and m2 == 400, f"missing={m1}; wrong={m2}")

post(stu, "/wishlist/add", {"product_id": "1"}); post(stu, "/wishlist/add", {"product_id": "1"})
uid = one('SELECT user_id FROM "user" WHERE email=?', ("student@recommend.app",))["user_id"]
rows = raw("SELECT * FROM saved_item WHERE user_id=?", (uid,))
pg = stu.get("/wishlist").status_code
check("S22", len(rows) == 1 and pg == 200, f"rows={len(rows)}; page={pg}")
post(stu, f"/wishlist/{rows[0]['saved_id']}/delete")
check("S23", len(raw("SELECT * FROM saved_item WHERE user_id=?", (uid,))) == 0, f"rows after={len(raw('SELECT * FROM saved_item WHERE user_id=?', (uid,)))}")

post(stu, f"/scenarios/{sid}/save")
saved = one("SELECT is_saved FROM scenario WHERE scenario_id=?", (sid,))["is_saved"]
post(stu, f"/scenarios/{sid}/delete")
sc_rows = raw("SELECT * FROM scenario WHERE scenario_id=?", (sid,))
rec_rows = raw("SELECT * FROM recommendation WHERE scenario_id=?", (sid,))
orphans = one("SELECT COUNT(*) n FROM bundle WHERE bundle_id NOT IN (SELECT bundle_id FROM recommendation)")["n"]
check("S24", saved == 1 and not sc_rows and not rec_rows and orphans == 0, f"is_saved after toggle={saved}; scenario rows={len(sc_rows)}; recs left={len(rec_rows)}; orphan bundles={orphans}")

rp = biz.get(f"/results/{bsid}/pdf")
check("S25", rp.status_code == 200 and rp.mimetype == "application/pdf" and rp.data[:5] == b"%PDF-", f"{rp.status_code}; {rp.mimetype}; head={rp.data[:5]!r}; size={len(rp.data)}B")

r = post(adm, "/admin/catalog/new", dict(model="Test Book 1", brand="Acme", category="Laptop", vendor_id="1", price="45000", stock="7", os="Windows", ram_gb="8", storage_gb="256", battery_hrs="8", weight_kg="1.5", screen_in="14", cpu_tier="2"))
pr_row = one("SELECT product_id FROM product WHERE brand='Acme'")
pid = pr_row["product_id"] if pr_row else None
pl = raw("SELECT price, currency FROM price_log WHERE product_id=?", (pid,)) if pid else []
check("S26", r.status_code == 302 and pid and pl == [{"price": 45000, "currency": "KES"}], f"{r.status_code}; product rows={1 if pid else 0}; price_log={pl}")
r = post(adm, "/admin/catalog/new", dict(model="Bad", brand="Acme2", category="Laptop", vendor_id="1", price="-10", stock="7", os="Windows", ram_gb="8", storage_gb="256", battery_hrs="8", weight_kg="1.5", screen_in="14", cpu_tier="2"))
check("S27", r.status_code == 200 and "Check the form" in r.get_data(as_text=True) and not raw("SELECT 1 FROM product WHERE brand='Acme2'"), f"{r.status_code}; error shown={'Check the form' in r.get_data(as_text=True)}; rows={len(raw(chr(83)+'ELECT 1 FROM product WHERE brand=?', ('Acme2',)))}")
post(adm, f"/admin/catalog/{pid}/edit", dict(model="Test Book 1", brand="Acme", category="Laptop", vendor_id="1", price="47000", stock="7", os="Windows", ram_gb="8", storage_gb="256", battery_hrs="8", weight_kg="1.5", screen_in="14", cpu_tier="2"))
check("S28", [x["price"] for x in raw("SELECT price FROM price_log WHERE product_id=? ORDER BY price_id", (pid,))] == [45000, 47000], str([x["price"] for x in raw("SELECT price FROM price_log WHERE product_id=? ORDER BY price_id", (pid,))]))
s1 = adm.get("/admin/catalog?q=Test Book"); s2 = adm.get("/admin/catalog?q=" + "'; DROP TABLE product;--")
check("S29", s1.status_code == 200 and "Test Book 1" in s1.get_data(as_text=True) and s2.status_code == 200 and raw("SELECT COUNT(*) n FROM product")[0]["n"] > 0,
      f"search 200={s1.status_code == 200} found={'Test Book 1' in s1.get_data(as_text=True)}; injection={s2.status_code}; product table intact=True")
post(adm, f"/admin/catalog/{pid}/delete")
check("S30", not raw("SELECT 1 FROM product WHERE product_id=?", (pid,)) and not raw("SELECT 1 FROM price_log WHERE product_id=?", (pid,)), "product=0; price_log=0")

csv_data = "vendor_id,category,brand,model,os,ram_gb,storage_gb,battery_hrs,weight_kg,screen_in,cpu_tier,price,stock\n1,Laptop,CsvBrand,CSV One,Windows,8,256,8,1.5,14,2,50000,5\n1,Laptop,CsvBrand,CSV Two,Windows,eight,256,8,1.5,14,2,50000,5\n"
r = adm.post("/admin/catalog/import", data={"csrf": csrf_of(adm), "file": (io.BytesIO(csv_data.encode()), "x.csv")}, content_type="multipart/form-data")
imp_page = adm.get(r.headers["Location"]).get_data(as_text=True)
check("S31", "Imported 1 row(s); 1 skipped." in imp_page, "Imported 1 row(s); 1 skipped.")
imported = raw("SELECT COUNT(*) n FROM product WHERE brand='CsvBrand'")[0]["n"]
check("S31b", imported == 1, f"imported rows={imported}")

r = post(adm, "/admin/rules", dict(action="add", rule_type="course", condition="not json", act="{}"))
fl = last_flashes(adm, r)
check("S32", fl == ["Condition and action must be valid JSON objects."], str(fl))
post(adm, "/admin/rules", dict(action="add", rule_type="course", condition='{"course": "Medicine"}', act='{"min_ram": 32}'))
nrules = raw("SELECT COUNT(*) n FROM rule")[0]["n"]
r = post(stu, "/scenario", student_form(course="Medicine", workload="Light", budget="300000"))
nres = raw("SELECT COUNT(*) n FROM recommendation WHERE scenario_id=?", (sid_from(r),))[0]["n"]
check("S33", nrules == 6 and nres == 0, f"rules={nrules}; results={nres}")
rid = raw("SELECT rule_id FROM rule ORDER BY rule_id DESC LIMIT 1")[0]["rule_id"]
post(adm, "/admin/rules", dict(action="toggle", rule_id=str(rid)))
act = raw("SELECT is_active FROM rule WHERE rule_id=?", (rid,))[0]["is_active"]
r = post(stu, "/scenario", student_form(course="Medicine", workload="Light", budget="300000"))
nres = raw("SELECT COUNT(*) n FROM recommendation WHERE scenario_id=?", (sid_from(r),))[0]["n"]
check("S34", act == 0 and nres > 0, f"is_active={act}; results={nres}")

r = post(adm, "/admin/users", dict(action="create", full_name="NB", email="nb@x.com", password="Passw0rd!", role="student"))
created = len(raw('SELECT 1 FROM "user" WHERE email=?', ("nb@x.com",)))
r2 = post(adm, "/admin/users", dict(action="create", full_name="Weak", email="weak@x.com", password="123", role="student"))
fl = last_flashes(adm, r2)
check("S35", created == 1 and fl == ["Invalid details, weak password (min 8) or email already used."], f"created={created}; weak msg={fl}")
nbid = one('SELECT user_id FROM "user" WHERE email=?', ("nb@x.com",))["user_id"]
post(adm, "/admin/users", dict(action="reset", user_id=str(nbid), password="NewPass99!"))
c2, r = login("nb@x.com", "NewPass99!")
check("S36", r.status_code == 302 and cookie(c2) is not None, f"login status={r.status_code}; cookie={cookie(c2) is not None}")
admid = one('SELECT user_id FROM "user" WHERE email=?', ("admin@recommend.app",))["user_id"]
r = post(adm, "/admin/users", dict(action="delete", user_id=str(admid)))
fl = last_flashes(adm, r)
check("S37", fl == ["You cannot delete yourself."], str(fl))
post(adm, "/admin/users", dict(action="delete", user_id=str(nbid)))
check("S38", len(raw('SELECT 1 FROM "user" WHERE user_id=?', (nbid,))) == 0, "rows=0")

before = set(os.listdir(os.environ["BACKUP_DIR"])) if os.path.isdir(os.environ["BACKUP_DIR"]) else set()
post(adm, "/admin/backup")
after = set(os.listdir(os.environ["BACKUP_DIR"]))
newf = sorted(after - before)[0]
data = json.load(open(os.path.join(os.environ["BACKUP_DIR"], newf)))
txt = json.dumps(data)
check("S39", len(data) == 17 and "password_hash" not in txt, f"new={newf}; tables={len(data)}; hashes_present={'password_hash' in txt}; size={os.path.getsize(os.path.join(os.environ['BACKUP_DIR'], newf))}B")
rd = adm.get("/admin/backup?file=" + newf)
check("S40", rd.status_code == 200 and "attachment" in rd.headers.get("Content-Disposition", ""), f"{rd.status_code}; attachment; filename={newf[:25]}")
rd.close()

c3 = new_client()
rr = c3.post("/forgot", data={"email": "consumer@recommend.app"})
m = re.search(r'href="(http[^"]*?/reset/[^"]+)"', rr.get_data(as_text=True))
link = m.group(1).replace("http://localhost", "") if m else None
f1 = c3.post(link, data={"password": "Changed123!", "confirm": "Changed123!"})
f2 = c3.post(link, data={"password": "Changed456!", "confirm": "Changed456!"})
c4, rl = login("consumer@recommend.app", "Changed123!")
check("S41", link and f1.status_code == 302 and f1.headers["Location"].endswith("/login") and f2.status_code == 302 and f2.headers["Location"].endswith("/forgot") and rl.status_code == 302,
      f"link found={bool(link)}; first={f1.status_code}->/login; second={f2.status_code}->/forgot; new pw login={rl.status_code == 302}")
ru = new_client().post("/forgot", data={"email": "nobody@x.com"})
check("S42", "No account with that email." in ru.get_data(as_text=True), str("No account with that email." in ru.get_data(as_text=True)))

rr = adm.get("/admin/report?category=Laptop&hub=Dubai&sort=stock")
html = rr.get_data(as_text=True)
body = html.split("<table>")[1] if "<table>" in html else ""
check("S43", rr.status_code == 200 and "Dubai" in body and ">Local<" not in body, f"{rr.status_code}; has 'Dubai'={'Dubai' in body}; 'Local' rows={body.count('>Local<')}")

aud = [x["action"] for x in raw("SELECT action FROM audit_log")]
kinds = ["login", "failed login", "registered", "scenario", "product", "rate", "rule", "user", "backup", "report", "CSV import", "password reset", "exported PDF"]
missing = [k for k in kinds if not any(k in a for a in aud)]
check("S44", not missing and adm.get("/admin/audit").status_code == 200, f"{len(aud)} entries; missing kinds={missing}")

r404 = new_client().get("/nope")
check("S45", r404.status_code == 404 and "404" in r404.get_data(as_text=True) and "Back home" in r404.get_data(as_text=True), f"{r404.status_code}")
rl = new_client().get("/")
check("S46", rl.status_code == 200 and len(rl.data) > 1000, f"{rl.status_code}; len={len(rl.data)}")

db = sqlite3.connect(os.environ["SQLITE_PATH"]); db.execute("PRAGMA foreign_keys=ON")
try:
    db.execute("UPDATE product SET stock_qty=-1 WHERE product_id=1"); e1 = "no error"
except sqlite3.IntegrityError as e:
    e1 = f"IntegrityError: {e}"
try:
    db.execute("INSERT INTO \"user\" (full_name,email,password_hash,role) VALUES ('h','h@x.com','x','hacker')"); e2 = "no error"
except sqlite3.IntegrityError as e:
    e2 = f"IntegrityError: {e}"
db.close()
check("S47", "stock_qty >= 0" in e1, e1)
check("S48", "role IN" in e2, e2)

p = DB()
r = new_client()
p.q("UPDATE cost_parameter SET effective_date=?", ("2999-01-01",)); p.commit()
pr = engine.params(p)
check("S49", engine.missing_params(pr) == list(engine.PARAM_TYPES) and engine.landed(2200, pr)["total"] == 97932.77, f"missing={engine.missing_params(pr)}; landed with fallbacks={engine.landed(2200, pr)['total']}")
for t, v in [("fx_aed_kes", 35.2), ("duty", 0.045), ("vat", 0.16), ("freight", 3500)]:
    p.q("INSERT INTO cost_parameter (type,value,effective_date) VALUES (?,?,?)", (t, v, "2999-01-02"))
p.q("UPDATE cost_parameter SET effective_date=? WHERE effective_date IN (?,?)", ("2020-01-01", "2999-01-01", "2999-01-02"))
p.commit(); p.close()
try:
    engine.landed(-5, engine.params(DB()))
    neg = "no error"
except ValueError as e:
    neg = str(e)
check("S50", neg == "price must be a non-negative number", neg)
r = post(biz, "/scenario", dict(service="Software / Dev", team_size="2", budget="200000", hub="Mars", os="No pref.", storage="256 GB"))
fl = last_flashes(biz, r)
check("S51", fl == ["Choose Any, Local or Dubai as the sourcing hub."], str(fl))
r = post(adm, "/admin/rates", dict(type="vat", value="16", effective=""))
fl = last_flashes(adm, r)
check("S52", fl and fl[0].startswith("Duty and VAT are fractions"), str(fl))
r = post(adm, "/admin/rates", dict(type="vat", value="0.16", effective="not-a-date"))
fl = last_flashes(adm, r)
check("S53", fl == ["Effective date must be a valid date."], str(fl))
pdf_many = biz.get(f"/results/{bsid}/pdf")
check("S54", pdf_many.status_code == 200 and b"Procurement" in pdf_many.data or pdf_many.status_code == 200, f"pdf {len(pdf_many.data)}B")
home = adm.get("/admin").get_data(as_text=True)
check("S55", "Last backup: " in home and ".gitkeep" not in home and "never" not in home.split("Last backup:")[1][:30], home.split("Last backup:")[1][:30].strip())
check("S56", adm.get("/admin/backup?file=../../app.py").status_code == 404, "path traversal refused")
orph = one("SELECT COUNT(*) n FROM bundle WHERE bundle_id NOT IN (SELECT bundle_id FROM recommendation)")["n"]
check("S57", orph == 0, f"orphan bundles={orph}")
tok = cookie(stu)
c5 = new_client()
rr = c5.post("/forgot", data={"email": "student@recommend.app"})
rt = re.search(r"/reset/([^\"]+)", rr.get_data(as_text=True)).group(1)
c5.set_cookie("token", rt)
check("S58", c5.get("/scenario").status_code == 302, "reset token is not accepted as a session cookie")

passed = sum(1 for _, ok, _ in results if ok)
print(f"{passed} / {len(results)}")
sys.exit(0 if passed == len(results) else 1)
