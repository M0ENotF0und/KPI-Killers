import os, io, re, json, csv, math, hmac, secrets, functools, threading
from datetime import datetime, date, timedelta, timezone
import jwt
from flask import Flask, g, render_template, request, redirect, url_for, flash, make_response, abort, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from db import DB, audit, init_db, jl, BASE, BACKUP_DIR, PROFILE_TABLES
import engine

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

def load_secret():
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = os.path.join(BASE, ".secret_key")
    try:
        with open(path, encoding="utf-8") as fh:
            key = fh.read().strip()
    except OSError:
        key = ""
    if not key:
        key = secrets.token_hex(32)
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(key)
            os.chmod(path, 0o600)
        except OSError:
            pass
    return key

SECRET = load_secret()
app.secret_key = SECRET
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
COMPANY = os.environ.get("COMPANY_NAME", "IT Recommender Ltd")
ROLES = ("student", "business", "consumer")
COURSES = ["Computer Science", "Engineering", "Business", "Medicine", "Arts & Design", "Education"]
SERVICES = ["Software / Dev", "Design studio", "Office / Admin", "Retail / Sales"]
NEEDS = ["Browsing & streaming", "Office & study", "Gaming", "Video editing"]
RANGES = {"Under KES 60,000": 60000, "KES 60,000 - 100,000": 100000, "KES 100,000 - 150,000": 150000, "Above KES 150,000": 10**7}
STORAGE = {"256 GB": 256, "512 GB": 512, "1 TB+": 1024}
OS_CHOICES = ("Windows", "macOS", "Linux", "No pref.")
HUBS = ("Any", "Local", "Dubai")
FORMS = ("No preference", "Standard", "Lightweight", "Large screen")
CATEGORIES = ("Laptop", "Accessory")
MAX_MONEY = 10**9
BACKUP_RE = re.compile(r"^backup_\d{8}_\d{6}\.json$")

@app.before_request
def load():
    g.db = None
    g.user = None
    g.csrf = ""
    if request.endpoint == "static":
        return
    g.db = DB()
    tok = request.cookies.get("token")
    if tok:
        try:
            c = jwt.decode(tok, SECRET, algorithms=["HS256"])
            if c.get("typ") == "session":
                user = g.db.q('SELECT * FROM "user" WHERE user_id=?', (c["uid"],), one=True)
                if user:
                    g.user = user
                    g.csrf = c["csrf"]
        except (jwt.PyJWTError, KeyError, TypeError):
            pass
    if request.method == "POST" and g.user and not hmac.compare_digest(str(request.form.get("csrf", "")), str(g.csrf)):
        abort(400, "Invalid form token. Reload the page and try again.")

@app.after_request
def finish(resp):
    if getattr(g, "db", None):
        (g.db.commit if resp.status_code < 400 else g.db.rollback)()
    return resp

@app.teardown_request
def close(_):
    if getattr(g, "db", None):
        g.db.close()

@app.context_processor
def inject():
    return dict(me=g.user, csrf=getattr(g, "csrf", ""), jl=jl)

@app.template_filter("img")
def img(path):
    if not path:
        return ""
    if path.startswith(("http://", "https://")):
        return path
    return url_for("static", filename=path)

@app.template_filter("dt")
def dt(v):
    return str(v)[:16]

@app.template_filter("kes")
def kes(v):
    return f"{(v or 0):,.0f}"

def login_required(f):
    @functools.wraps(f)
    def w(*a, **k):
        if not g.user:
            return redirect(url_for("login"))
        return f(*a, **k)
    return w

def role_required(*roles):
    def deco(f):
        @functools.wraps(f)
        @login_required
        def w(*a, **k):
            if g.user["role"] not in roles:
                abort(403)
            return f(*a, **k)
        return w
    return deco

@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
@app.errorhandler(500)
def err(e):
    if getattr(g, "db", None):
        try:
            g.db.rollback()
        except Exception:
            pass
    if not hasattr(e, "code"):
        from werkzeug.exceptions import InternalServerError
        e = InternalServerError()
    return render_template("error.html", e=e), e.code

def home_for(u):
    return url_for("admin_home") if u["role"] == "admin" else url_for("scenario")

def number(v, lo=0, hi=None):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x) or x < lo or (hi is not None and x > hi):
        return None
    return x

def backup_files():
    if not os.path.isdir(BACKUP_DIR):
        return []
    return sorted((f for f in os.listdir(BACKUP_DIR) if BACKUP_RE.match(f)), reverse=True)

def session_token(uid):
    return jwt.encode({"typ": "session", "uid": uid, "csrf": secrets.token_hex(16), "exp": datetime.now(timezone.utc) + timedelta(hours=8)}, SECRET, algorithm="HS256")

@app.route("/")
def index():
    p = engine.params(g.db)
    return render_template("landing.html", picks=engine.featured(g.db, 3), stats=engine.catalogue_stats(g.db), p=p,
                           home=home_for(g.user) if g.user else None)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        pw = request.form.get("password", "")
        u = g.db.q('SELECT * FROM "user" WHERE email=?', (email,), one=True)
        if u and check_password_hash(u["password_hash"], pw):
            audit(g.db, u["user_id"], "login")
            r = make_response(redirect(home_for(u)))
            r.set_cookie("token", session_token(u["user_id"]), httponly=True, samesite="Lax", secure=COOKIE_SECURE, max_age=8 * 3600)
            return r
        audit(g.db, None, "failed login: " + email[:40])
        flash("Invalid email or password.", "error")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        name = f.get("full_name", "").strip()
        email = f.get("email", "").strip().lower()
        pw = f.get("password", "")
        errs = []
        if not name:
            errs.append("Full name is required.")
        elif len(name) > 100:
            errs.append("Full name must be 100 characters or fewer.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 150:
            errs.append("Enter a valid email.")
        if len(pw) < 8:
            errs.append("Password must be at least 8 characters.")
        if pw != f.get("confirm", ""):
            errs.append("Passwords do not match.")
        if f.get("role") not in ROLES:
            errs.append("Choose an account type.")
        if not errs and g.db.q('SELECT 1 FROM "user" WHERE email=?', (email,)):
            errs.append("That email is already registered.")
        if errs:
            for e in errs:
                flash(e, "error")
        else:
            uid = new_user(name, email, pw, f["role"])
            audit(g.db, uid, "registered")
            flash("Account created. Please log in.", "ok")
            return redirect(url_for("login"))
    return render_template("register.html", roles=ROLES)

def new_user(name, email, pw, role):
    uid = g.db.q('INSERT INTO "user" (full_name,email,password_hash,role) VALUES (?,?,?,?) RETURNING user_id', (name, email, generate_password_hash(pw), role))[0]["user_id"]
    tbl = PROFILE_TABLES.get(role)
    if tbl:
        g.db.q(f"INSERT INTO {tbl} (user_id) VALUES (?)", (uid,))
    return uid

def ensure_profile(role, uid):
    tbl = PROFILE_TABLES[role]
    g.db.q(f"INSERT INTO {tbl} (user_id) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM {tbl} WHERE user_id=?)", (uid, uid))

@app.route("/logout", methods=["POST"])
@login_required
def logout():
    audit(g.db, g.user["user_id"], "logout")
    r = make_response(redirect(url_for("login")))
    r.delete_cookie("token")
    return r

@app.route("/scenario", methods=["GET", "POST"])
@role_required("student", "business", "consumer")
def scenario():
    role = g.user["role"]
    uid = g.user["user_id"]
    if request.method == "GET":
        ensure_profile(role, uid)
        prof = g.db.q(f"SELECT * FROM {PROFILE_TABLES[role]} WHERE user_id=?", (uid,), one=True) or {}
        return render_template("scenario.html", role=role, prof=prof, courses=COURSES, services=SERVICES, needs=NEEDS, ranges=RANGES, storage=STORAGE, forms=FORMS)
    f = request.form
    errs = []
    os_pref = f.get("os", "No pref.")
    st = f.get("storage", "256 GB")
    erg = [e for e in f.getlist("erg") if e in ("Light weight", "Big screen", "Long battery")]
    if os_pref not in OS_CHOICES:
        errs.append("Choose a valid operating system.")
    if st not in STORAGE:
        errs.append("Choose a valid storage size.")
    b = number(f.get("budget", ""), 0, MAX_MONEY)
    budget = -1 if b is None else b
    ctx = {"role": role}
    qty = 1
    hub = "Any"
    if role == "student":
        if f.get("course") not in COURSES:
            errs.append("Select your course.")
        if f.get("workload") not in ("Light", "Moderate", "Heavy"):
            errs.append("Select a workload.")
        ctx.update(course=f.get("course"), workload=f.get("workload"))
        unit = budget
        summary = f"Student | {f.get('course')} | {f.get('workload')} | budget {budget:,.0f}"
    elif role == "business":
        team = number(f.get("team_size", ""), 1, 10000)
        if team is None or team != int(team):
            team = 0
            errs.append("Team size must be a positive number.")
        team = int(team)
        if f.get("service") not in SERVICES:
            errs.append("Select a service model.")
        hub = f.get("hub", "Any")
        if hub not in HUBS:
            errs.append("Choose Any, Local or Dubai as the sourcing hub.")
            hub = "Any"
        ctx.update(service_model=f.get("service"))
        qty = max(team, 1)
        unit = budget / qty
        summary = f"Business | {f.get('service')} | {team} seats | dept budget {budget:,.0f} | hub {hub}"
    else:
        if f.get("needs") not in NEEDS:
            errs.append("Select your daily needs.")
        if f.get("range") not in RANGES:
            errs.append("Select a price range.")
        if f.get("form", "No preference") not in FORMS:
            errs.append("Choose a valid form factor.")
        budget = RANGES.get(f.get("range"), -1)
        unit = budget
        ctx.update(daily_needs=f.get("needs"))
        if f.get("form") == "Lightweight":
            erg.append("Light weight")
        if f.get("form") == "Large screen":
            erg.append("Big screen")
        summary = f"Consumer | {f.get('needs')} | {f.get('range')} | {f.get('form', 'No preference')}"
    if budget < 0 and role != "consumer":
        errs.append("Budget must be a number and at least 0.")
    if errs:
        for e in errs:
            flash(e, "error")
        return redirect(url_for("scenario"))
    res, p = engine.recommend(g.db, ctx, unit, os_pref, STORAGE[st], hub, qty, erg)
    sid = engine.save_scenario(g.db, uid, budget, os_pref, st, summary, res, p, qty)
    ensure_profile(role, uid)
    if role == "student":
        g.db.q("UPDATE student_profile SET course=?, est_workload=? WHERE user_id=?", (f["course"], f["workload"], uid))
    elif role == "business":
        g.db.q("UPDATE business_profile SET service_model=?, team_size=?, dept_budget_kes=?, sourcing_hub=? WHERE user_id=?", (f["service"], qty, budget, hub, uid))
    else:
        g.db.q("UPDATE consumer_profile SET daily_needs=?, price_range=?, form_factor=? WHERE user_id=?", (f["needs"], f["range"], f.get("form", "No preference"), uid))
    audit(g.db, uid, f"scenario #{sid} created")
    return redirect(url_for("results", sid=sid))

def load_results(sid):
    sc = g.db.q("SELECT * FROM scenario WHERE scenario_id=?", (sid,), one=True)
    if not sc or (sc["user_id"] != g.user["user_id"] and g.user["role"] != "admin"):
        abort(404)
    p = engine.params(g.db)
    allm = engine.models(g.db, p)
    recs = g.db.q("""SELECT r.rec_id, r.rank, r.value_score, b.name, b.total_price_kes, (SELECT MAX(qty) FROM bundle_item WHERE bundle_id=b.bundle_id) AS qty
                     FROM recommendation r JOIN bundle b ON b.bundle_id=r.bundle_id WHERE r.scenario_id=? ORDER BY r.rank""", (sid,))
    for r in recs:
        r["m"] = allm.get(r["name"])
        r["why"] = engine.explain(r["m"]) if r["m"] else []
    return sc, recs, p

@app.route("/results/<int:sid>")
@role_required("student", "business", "consumer")
def results(sid):
    sc, recs, p = load_results(sid)
    saved = {r["product_id"] for r in g.db.q("SELECT product_id FROM saved_item WHERE user_id=?", (g.user["user_id"],))}
    vals = [v["total"] for r in recs if r["m"] for v in (r["m"]["local"], r["m"]["dubai"]) if v]
    return render_template("results.html", sc=sc, recs=recs, saved=saved, mx=max(vals or [1]) or 1, warn=engine.missing_params(p))

class PdfWriter:
    def __init__(self, buf):
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas
        self.c = canvas.Canvas(buf, pagesize=A4)
        self.w, self.h = A4
        self.page = 1
        self.y = self.h - 50
        self.footer()

    def footer(self):
        self.c.setFont("Helvetica-Oblique", 8)
        self.c.drawString(50, 30, "Landed-cost rates are estimates; verify with your clearing agent before purchase.")
        self.c.drawRightString(self.w - 50, 30, f"Page {self.page}")

    def room(self, need):
        if self.y - need < 55:
            self.c.showPage()
            self.page += 1
            self.y = self.h - 50
            self.footer()

    def text(self, s, font="Helvetica", size=10, indent=0, gap=3):
        from reportlab.lib.utils import simpleSplit
        for part in simpleSplit(s, font, size, self.w - 100 - indent):
            self.room(size + gap)
            self.c.setFont(font, size)
            self.c.drawString(50 + indent, self.y, part)
            self.y -= size + gap

    def skip(self, n):
        self.y -= n

    def done(self):
        self.c.save()

@app.route("/results/<int:sid>/pdf")
@role_required("student", "business", "consumer")
def results_pdf(sid):
    sc, recs, p = load_results(sid)
    buf = io.BytesIO()
    w = PdfWriter(buf)
    w.text("IT Recommender - Procurement summary sheet", "Helvetica-Bold", 16, gap=6)
    w.text(f"{g.user['full_name']} ({g.user['role']}) | {datetime.now():%d %b %Y} | Scenario #{sc['scenario_id']}", size=9)
    w.text(f"Budget KES {sc['budget_cap_kes']:,.0f} | OS: {sc['brand_os_pref'] or 'No pref.'} | Minimum storage: {sc['storage_pref'] or '-'}", size=9)
    w.text(f"Rates used: 1 AED = KES {p['fx_aed_kes']['value']:g} | duty {p['duty']['value'] * 100:g}% | freight KES {p['freight']['value']:,.0f} | VAT {p['vat']['value'] * 100:g}%", size=9)
    w.skip(10)
    if not recs:
        w.text("No laptops matched this scenario. Try a higher budget, lower storage, or No pref. for OS.")
    for r in recs:
        w.room(90)
        w.text(f"#{r['rank']}  {r['name']}   (value score {r['value_score']})", "Helvetica-Bold", 12, gap=4)
        m = r["m"]
        if m:
            s = m["specs"]
            wh = f" ({s['battery_wh']}Wh)" if s.get("battery_wh") else ""
            w.text(f"{s.get('os', '-')} | {s.get('ram_gb', '-')}GB RAM | {s.get('storage_gb', '-')}GB | {s.get('battery_hrs', '-')}h battery{wh} | {s.get('weight_kg', '-')}kg | {s.get('screen_in', '-')} in", indent=10)
            for line in r["why"]:
                w.text("- " + line, size=9, indent=10)
            if m["local"]:
                w.text(f"Local ({m['local']['vendor']}): KES {m['local']['total']:,.0f}" + (f"  {m['local']['url']}" if m["local"]["url"] else ""), indent=10)
            if m["dubai"]:
                d = m["dubai"]
                w.text(f"Dubai landed ({d['vendor']}): KES {d['total']:,.0f} = price {d['base']:,.0f} + duty {d['duty']:,.0f} + freight {d['freight']:,.0f} + VAT {d['vat']:,.0f}" + (f"  {d['url']}" if d["url"] else ""), indent=10)
            if r["qty"] and r["qty"] > 1:
                w.text(f"{r['qty']} seats, best option total: KES {r['total_price_kes']:,.0f}", indent=10)
        else:
            w.text("This model is no longer in the catalogue.", indent=10)
        w.skip(8)
    w.done()
    buf.seek(0)
    audit(g.db, g.user["user_id"], f"exported PDF #{sid}")
    return send_file(buf, mimetype="application/pdf", download_name=f"recommendation_{sid}.pdf")

@app.route("/scenarios")
@role_required("student", "business", "consumer")
def scenarios():
    rows = g.db.q("""SELECT s.*, (SELECT COUNT(*) FROM recommendation r WHERE r.scenario_id=s.scenario_id) AS n
                     FROM scenario s WHERE s.user_id=? ORDER BY scenario_id DESC""", (g.user["user_id"],))
    return render_template("scenarios.html", rows=rows)

@app.route("/scenarios/<int:sid>/<action>", methods=["POST"])
@role_required("student", "business", "consumer")
def scenario_action(sid, action):
    if action not in ("save", "delete"):
        abort(404)
    sc = g.db.q("SELECT * FROM scenario WHERE scenario_id=? AND user_id=?", (sid, g.user["user_id"]), one=True) or abort(404)
    if action == "save":
        g.db.q("UPDATE scenario SET is_saved=? WHERE scenario_id=?", (not sc["is_saved"], sid))
        audit(g.db, g.user["user_id"], f"scenario #{sid} save toggled")
    else:
        engine.purge_scenarios(g.db, "scenario_id=? AND user_id=?", (sid, g.user["user_id"]))
        audit(g.db, g.user["user_id"], f"scenario #{sid} deleted")
        return redirect(url_for("scenarios"))
    return redirect(request.referrer or url_for("scenarios"))

@app.route("/wishlist")
@role_required("student", "business", "consumer")
def wishlist():
    rows = g.db.q("""SELECT si.saved_id, si.kind, p.product_id, p.brand, p.specs, p.image_url, p.image_src, p.source_url, v.name AS vendor, v.hub, v.purchase_url,
        (SELECT price FROM price_log WHERE product_id=p.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS price,
        (SELECT currency FROM price_log WHERE product_id=p.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS currency
        FROM saved_item si JOIN product p ON p.product_id=si.product_id JOIN vendor v ON v.vendor_id=p.vendor_id WHERE si.user_id=? ORDER BY si.saved_id DESC""", (g.user["user_id"],))
    return render_template("wishlist.html", rows=rows)

@app.route("/wishlist/add", methods=["POST"])
@role_required("student", "business", "consumer")
def wishlist_add():
    try:
        pid = int(request.form.get("product_id", ""))
    except ValueError:
        abort(400, "Invalid product.")
    if not g.db.q("SELECT 1 FROM product WHERE product_id=?", (pid,)):
        abort(404)
    if not g.db.q("SELECT 1 FROM saved_item WHERE user_id=? AND product_id=?", (g.user["user_id"], pid)):
        g.db.q("INSERT INTO saved_item (user_id,product_id,kind) VALUES (?,?,'wishlist')", (g.user["user_id"], pid))
        audit(g.db, g.user["user_id"], f"wishlist add p{pid}")
    flash("Saved to wishlist.", "ok")
    return redirect(request.referrer or url_for("wishlist"))

@app.route("/wishlist/<int:sid>/delete", methods=["POST"])
@role_required("student", "business", "consumer")
def wishlist_del(sid):
    g.db.q("DELETE FROM saved_item WHERE saved_id=? AND user_id=?", (sid, g.user["user_id"]))
    audit(g.db, g.user["user_id"], f"wishlist remove #{sid}")
    return redirect(url_for("wishlist"))

@app.route("/admin")
@role_required("admin")
def admin_home():
    n = lambda sql: g.db.q(sql, one=True)["n"]
    bk = backup_files()
    last = None
    if bk:
        m = re.match(r"backup_(\d{8})_(\d{6})\.json", bk[0])
        last = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").strftime("%d %b %Y %H:%M")
    stats = dict(items=n("SELECT COUNT(*) n FROM product"), users=n('SELECT COUNT(*) n FROM "user"'), scenarios=n("SELECT COUNT(*) n FROM scenario"),
                 alerts=n("SELECT COUNT(*) n FROM product WHERE stock_qty < 5"), backup=last or "never")
    low = g.db.q("SELECT p.product_id, p.brand, p.specs, p.stock_qty, v.name AS vendor FROM product p JOIN vendor v ON v.vendor_id=p.vendor_id WHERE p.stock_qty < 5 ORDER BY p.stock_qty, p.product_id LIMIT 10")
    return render_template("admin/home.html", s=stats, low=low, warn=engine.missing_params(engine.params(g.db)),
                           recent=g.db.q('SELECT a.*, u.full_name FROM audit_log a LEFT JOIN "user" u ON u.user_id=a.user_id ORDER BY log_id DESC LIMIT 8'))

PROD_SQL = """SELECT p.*, v.name AS vendor, v.hub,
  (SELECT price FROM price_log WHERE product_id=p.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS price,
  (SELECT currency FROM price_log WHERE product_id=p.product_id ORDER BY logged_at DESC, price_id DESC LIMIT 1) AS currency
  FROM product p JOIN vendor v ON v.vendor_id=p.vendor_id"""

SYNC = dict(running=False, log=[], started=None, finished=None, result=None)
SYNC_LOCK = threading.Lock()

def _run_sync(sites, cats, pages, limit):
    from scraper import sync as scraper_sync
    def log(msg):
        SYNC["log"].append(f"{datetime.now():%H:%M:%S}  {msg}")
        del SYNC["log"][:-200]
    try:
        st = scraper_sync.run(sites, cats, pages, limit, log=log)
        SYNC["result"] = {k: (len(v) if isinstance(v, list) else v) for k, v in st.items()}
    except Exception as e:
        log(f"sync failed: {type(e).__name__}: {e}")
    finally:
        SYNC["running"] = False
        SYNC["finished"] = datetime.now()

@app.route("/admin/sync", methods=["GET", "POST"])
@role_required("admin")
def admin_sync():
    from scraper.sites import SITES
    from scraper import config as sc
    if request.method == "POST":
        sites = [s for s in request.form.getlist("sites") if s in SITES]
        cats = [c for c in request.form.getlist("cats") if c in sc.QUERIES] or ["Laptop"]
        try:
            pages = min(max(int(request.form.get("pages", sc.DEFAULT_PAGES)), 1), 5)
            limit = min(max(int(request.form.get("limit", sc.DEFAULT_LIMIT)), 1), 200)
        except ValueError:
            flash("Pages and limit must be numbers.", "error")
            return redirect(url_for("admin_sync"))
        if not sites:
            flash("Pick at least one source.", "error")
            return redirect(url_for("admin_sync"))
        with SYNC_LOCK:
            if SYNC["running"]:
                flash("A sync is already running.", "error")
                return redirect(url_for("admin_sync"))
            SYNC.update(running=True, log=[], started=datetime.now(), finished=None, result=None)
        threading.Thread(target=_run_sync, args=(sites, cats, pages, limit), daemon=True).start()
        audit(g.db, g.user["user_id"], f"sync started: {','.join(sites)}"[:60])
        flash("Sync started.", "ok")
        return redirect(url_for("admin_sync"))
    return render_template("admin/sync.html", sites=SITES, sync=SYNC, cfg=sc, queries=sc.QUERIES,
                           live=g.db.q("SELECT COUNT(*) n FROM product WHERE source IS NOT NULL", one=True)["n"])

@app.route("/admin/sync/status")
@role_required("admin")
def admin_sync_status():
    return dict(running=SYNC["running"], log=SYNC["log"][-60:], result=SYNC["result"])

@app.route("/admin/catalog")
@role_required("admin")
def admin_catalog():
    s = request.args.get("q", "").strip()
    like = f"%{s}%"
    rows = g.db.q(PROD_SQL + " WHERE p.brand LIKE ? OR p.category LIKE ? OR CAST(p.specs AS TEXT) LIKE ? OR v.name LIKE ? ORDER BY p.product_id", (like,) * 4) if s else g.db.q(PROD_SQL + " ORDER BY p.product_id")
    return render_template("admin/catalog.html", rows=rows, q=s)

def parse_product_form(f):
    model = f.get("model", "").strip()
    price = number(f.get("price"), 0, MAX_MONEY)
    stock = number(f.get("stock"), 0, 10**6)
    if not model or len(model) > 120 or price is None or stock is None or stock != int(stock):
        return None
    if f.get("category") not in CATEGORIES or f.get("os") not in OS_CHOICES[:3]:
        return None
    if not f.get("brand", "").strip() or len(f["brand"]) > 50:
        return None
    specs = {"model": model, "os": f["os"]}
    for k, hi in (("ram_gb", 4096), ("storage_gb", 65536), ("battery_hrs", 100), ("cpu_tier", 5)):
        v = number(f.get(k) or 0, 0, hi)
        if v is None or v != int(v):
            return None
        specs[k] = int(v)
    for k, hi in (("weight_kg", 50), ("screen_in", 30)):
        v = number(f.get(k) or 0, 0, hi)
        if v is None:
            return None
        specs[k] = v
    if (f.get("battery_wh") or "").strip():
        wh = number(f["battery_wh"], 0, 1000)
        if wh is None:
            return None
        if wh > 0:
            specs["battery_wh"] = wh
    image_src = (f.get("image_src") or "").strip() or None
    if image_src is not None and not image_src.startswith(("http://", "https://")):
        return None
    return dict(price=price, stock=int(stock), specs=specs, image_src=image_src, brand=f["brand"].strip(), category=f["category"])

@app.route("/admin/catalog/new", methods=["GET", "POST"])
@app.route("/admin/catalog/<int:pid>/edit", methods=["GET", "POST"])
@role_required("admin")
def admin_product(pid=None):
    vendors = g.db.q("SELECT * FROM vendor ORDER BY name")
    cur = g.db.q(PROD_SQL + " WHERE p.product_id=?", (pid,), one=True) if pid else None
    if pid and not cur:
        abort(404)
    if request.method == "POST":
        f = request.form
        d = parse_product_form(f)
        v = None
        try:
            v = g.db.q("SELECT hub FROM vendor WHERE vendor_id=?", (int(f.get("vendor_id", "")),), one=True)
        except ValueError:
            pass
        if d is None or v is None:
            flash("Check the form: model required; price, stock and specs must be valid non-negative numbers.", "error")
            return render_template("admin/product_form.html", p=cur, vendors=vendors, f=f)
        curr = "KES" if v["hub"] == "Local" else "AED"
        vid = int(f["vendor_id"])
        if pid:
            if d["image_src"] != cur["image_src"]:
                g.db.q("UPDATE product SET image_url=NULL WHERE product_id=?", (pid,))
            g.db.q("UPDATE product SET vendor_id=?,category=?,brand=?,specs=?,stock_qty=?,image_src=? WHERE product_id=?", (vid, d["category"], d["brand"], json.dumps(d["specs"]), d["stock"], d["image_src"], pid))
            if cur["price"] != d["price"] or cur["currency"] != curr:
                g.db.q("INSERT INTO price_log (product_id,price,currency) VALUES (?,?,?)", (pid, d["price"], curr))
            audit(g.db, g.user["user_id"], f"product #{pid} edited")
        else:
            pid = g.db.q("INSERT INTO product (vendor_id,category,brand,specs,stock_qty,image_src) VALUES (?,?,?,?,?,?) RETURNING product_id", (vid, d["category"], d["brand"], json.dumps(d["specs"]), d["stock"], d["image_src"]))[0]["product_id"]
            g.db.q("INSERT INTO price_log (product_id,price,currency) VALUES (?,?,?)", (pid, d["price"], curr))
            audit(g.db, g.user["user_id"], f"product #{pid} added")
        flash("Product saved.", "ok")
        return redirect(url_for("admin_catalog"))
    return render_template("admin/product_form.html", p=cur, vendors=vendors, f=None)

@app.route("/admin/catalog/<int:pid>/delete", methods=["POST"])
@role_required("admin")
def admin_product_del(pid):
    g.db.q("DELETE FROM product WHERE product_id=?", (pid,))
    audit(g.db, g.user["user_id"], f"product #{pid} deleted")
    flash("Product deleted.", "ok")
    return redirect(url_for("admin_catalog"))

@app.route("/admin/catalog/import", methods=["POST"])
@role_required("admin")
def admin_import():
    fl = request.files.get("file")
    ok = bad = 0
    if not fl:
        flash("Choose a CSV file.", "error")
        return redirect(url_for("admin_catalog"))
    try:
        text = fl.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("The file must be UTF-8 text.", "error")
        return redirect(url_for("admin_catalog"))
    g.db.commit()
    for row in csv.DictReader(io.StringIO(text)):
        try:
            v = g.db.q("SELECT hub FROM vendor WHERE vendor_id=?", (int(row["vendor_id"]),), one=True)
            assert v
            form = {k: (row.get(k) or "").strip() for k in ("category", "brand", "model", "os", "ram_gb", "storage_gb", "battery_hrs", "weight_kg", "screen_in", "cpu_tier", "price", "stock", "battery_wh")}
            form["image_src"] = (row.get("image_url") or "").strip()
            d = parse_product_form(form)
            assert d
            pid = g.db.q("INSERT INTO product (vendor_id,category,brand,specs,stock_qty,image_src) VALUES (?,?,?,?,?,?) RETURNING product_id", (int(row["vendor_id"]), d["category"], d["brand"], json.dumps(d["specs"]), d["stock"], d["image_src"]))[0]["product_id"]
            g.db.q("INSERT INTO price_log (product_id,price,currency) VALUES (?,?,?)", (pid, d["price"], "KES" if v["hub"] == "Local" else "AED"))
            g.db.commit()
            ok += 1
        except Exception:
            g.db.rollback()
            bad += 1
    audit(g.db, g.user["user_id"], f"CSV import {ok} ok/{bad} bad")
    flash(f"Imported {ok} row(s); {bad} skipped.", "ok" if ok else "error")
    return redirect(url_for("admin_catalog"))

@app.route("/admin/rates", methods=["GET", "POST"])
@role_required("admin")
def admin_rates():
    if request.method == "POST":
        typ = request.form.get("type", "")
        val = number(request.form.get("value"), 0)
        eff = request.form.get("effective") or date.today().isoformat()
        try:
            date.fromisoformat(eff)
        except ValueError:
            flash("Effective date must be a valid date.", "error")
            return redirect(url_for("admin_rates"))
        if typ not in engine.PARAM_TYPES:
            flash("Choose a valid rate type.", "error")
        elif val is None:
            flash("Rate must be a non-negative number.", "error")
        elif typ == "fx_aed_kes" and val == 0:
            flash("The exchange rate must be greater than zero.", "error")
        elif typ in ("duty", "vat") and val > 1:
            flash("Duty and VAT are fractions between 0 and 1 (for example 0.16 for 16%).", "error")
        else:
            g.db.q("INSERT INTO cost_parameter (type,value,effective_date) VALUES (?,?,?)", (typ, val, eff))
            audit(g.db, g.user["user_id"], f"rate {typ} set {val}")
            flash("Rate saved.", "ok")
        return redirect(url_for("admin_rates"))
    p = engine.params(g.db)
    return render_template("admin/rates.html", rows=g.db.q("SELECT * FROM cost_parameter ORDER BY effective_date DESC, param_id DESC"), cur=p, warn=engine.missing_params(p))

@app.route("/admin/rules", methods=["GET", "POST"])
@role_required("admin")
def admin_rules():
    if request.method == "POST":
        f = request.form
        act = f.get("action", "")
        rid = f.get("rule_id", "")
        if act == "toggle":
            g.db.q("UPDATE rule SET is_active = NOT is_active WHERE rule_id=?", (rid,))
        elif act == "delete":
            g.db.q("DELETE FROM rule WHERE rule_id=?", (rid,))
        elif act == "add":
            try:
                c = json.loads(f["condition"])
                a = json.loads(f["act"])
                assert isinstance(c, dict) and isinstance(a, dict) and c
            except Exception:
                flash("Condition and action must be valid JSON objects.", "error")
                return redirect(url_for("admin_rules"))
            if not a or any(k not in ("min_ram", "min_storage_gb") or number(v, 0, 65536) is None for k, v in a.items()):
                flash("Action may only set min_ram and min_storage_gb to non-negative numbers.", "error")
                return redirect(url_for("admin_rules"))
            g.db.q("INSERT INTO rule (rule_type,condition,action,is_active) VALUES (?,?,?,TRUE)", (f.get("rule_type", "")[:40], json.dumps(c), json.dumps(a)))
        else:
            abort(400)
        audit(g.db, g.user["user_id"], f"rule {act}")
        return redirect(url_for("admin_rules"))
    return render_template("admin/rules.html", rows=g.db.q("SELECT * FROM rule ORDER BY rule_id"))

@app.route("/admin/users", methods=["GET", "POST"])
@role_required("admin")
def admin_users():
    if request.method == "POST":
        f = request.form
        act = f.get("action", "")
        try:
            target = int(f.get("user_id", "0"))
        except ValueError:
            target = 0
        if act == "create":
            email = f.get("email", "").strip().lower()
            name = f.get("full_name", "").strip() or email
            if len(f.get("password", "")) < 8 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or len(email) > 150 or len(name) > 100 or f.get("role") not in ROLES + ("admin",) or g.db.q('SELECT 1 FROM "user" WHERE email=?', (email,)):
                flash("Invalid details, weak password (min 8) or email already used.", "error")
            else:
                new_user(name, email, f["password"], f["role"])
                audit(g.db, g.user["user_id"], f"user created {email}"[:60])
                flash("User created.", "ok")
        elif act == "reset":
            if len(f.get("password", "")) < 8:
                flash("Password must be at least 8 characters.", "error")
            elif not g.db.q('SELECT 1 FROM "user" WHERE user_id=?', (target,)):
                flash("User not found.", "error")
            else:
                g.db.q('UPDATE "user" SET password_hash=? WHERE user_id=?', (generate_password_hash(f["password"]), target))
                audit(g.db, g.user["user_id"], f"password reset u{target}")
                flash("Password reset.", "ok")
        elif act == "delete":
            if target == g.user["user_id"]:
                flash("You cannot delete yourself.", "error")
            elif not g.db.q('SELECT 1 FROM "user" WHERE user_id=?', (target,)):
                flash("User not found.", "error")
            else:
                engine.purge_scenarios(g.db, "user_id=?", (target,))
                g.db.q('DELETE FROM "user" WHERE user_id=?', (target,))
                audit(g.db, g.user["user_id"], f"user deleted u{target}")
                flash("User deleted.", "ok")
        else:
            abort(400)
        return redirect(url_for("admin_users"))
    return render_template("admin/users.html", rows=g.db.q('SELECT * FROM "user" ORDER BY user_id'), roles=ROLES + ("admin",))

@app.route("/admin/audit")
@role_required("admin")
def admin_audit():
    return render_template("admin/audit.html", rows=g.db.q('SELECT a.*, u.full_name FROM audit_log a LEFT JOIN "user" u ON u.user_id=a.user_id ORDER BY log_id DESC LIMIT 300'))

TABLES = ["user", "student_profile", "business_profile", "consumer_profile", "vendor", "product", "price_log", "cost_parameter", "rule", "scenario", "bundle", "bundle_item", "recommendation", "landed_cost", "saved_item", "search_history", "audit_log"]

@app.route("/admin/backup", methods=["GET", "POST"])
@role_required("admin")
def admin_backup():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    if request.method == "POST":
        data = {t: g.db.q(f'SELECT * FROM "{t}"') for t in TABLES}
        for r in data["user"]:
            r.pop("password_hash", None)
        name = f"backup_{datetime.now():%Y%m%d_%H%M%S}.json"
        with open(os.path.join(BACKUP_DIR, name), "w", encoding="utf-8") as fh:
            json.dump(data, fh, default=str, indent=1)
        audit(g.db, g.user["user_id"], "backup created")
        flash(f"Backup {name} created.", "ok")
        return redirect(url_for("admin_backup"))
    fname = request.args.get("file")
    if fname:
        fname = os.path.basename(fname)
        if not BACKUP_RE.match(fname) or not os.path.isfile(os.path.join(BACKUP_DIR, fname)):
            abort(404)
        return send_file(os.path.join(BACKUP_DIR, fname), as_attachment=True)
    return render_template("admin/backup.html", files=backup_files())

def reset_token(u):
    return jwt.encode({"typ": "reset", "uid": u["user_id"], "fp": u["password_hash"][-12:], "exp": datetime.now(timezone.utc) + timedelta(minutes=30)}, SECRET, algorithm="HS256")

@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    link = None
    if request.method == "POST":
        u = g.db.q('SELECT * FROM "user" WHERE email=?', (request.form.get("email", "").strip().lower(),), one=True)
        if u:
            link = url_for("reset", token=reset_token(u), _external=True)
            audit(g.db, u["user_id"], "password reset requested")
        else:
            flash("No account with that email.", "error")
    return render_template("forgot.html", link=link)

@app.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    try:
        c = jwt.decode(token, SECRET, algorithms=["HS256"])
        assert c.get("typ") == "reset"
        u = g.db.q('SELECT * FROM "user" WHERE user_id=?', (c["uid"],), one=True)
        assert u and u["password_hash"][-12:] == c["fp"]
    except Exception:
        flash("This reset link is invalid, expired or already used.", "error")
        return redirect(url_for("forgot"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if len(pw) < 8 or pw != request.form.get("confirm", ""):
            flash("Passwords must match and be at least 8 characters.", "error")
        else:
            g.db.q('UPDATE "user" SET password_hash=? WHERE user_id=?', (generate_password_hash(pw), u["user_id"]))
            audit(g.db, u["user_id"], "password reset done")
            flash("Password changed. Please log in.", "ok")
            return redirect(url_for("login"))
    return render_template("reset.html")

@app.route("/help")
def help_page():
    return render_template("help.html")

@app.route("/admin/report")
@role_required("admin")
def admin_report():
    cat = request.args.get("category", "")
    hub = request.args.get("hub", "")
    sort = request.args.get("sort", "price")
    rows = g.db.q(PROD_SQL + " ORDER BY p.product_id")
    p = engine.params(g.db)
    out = []
    for r in rows:
        if r["price"] is None:
            continue
        r["model"] = (jl(r["specs"]) or {}).get("model", "")
        r["stock_qty"] = r["stock_qty"] or 0
        r["kes"] = r["price"] if r["currency"] == "KES" else engine.landed(r["price"], p)["total"]
        out.append(r)
    rows = [r for r in out if (not cat or r["category"] == cat) and (not hub or r["hub"] == hub)]
    rows.sort(key=lambda r: {"price": r["kes"], "stock": r["stock_qty"], "model": r["model"].lower()}.get(sort, r["kes"]))
    audit(g.db, g.user["user_id"], "report viewed")
    return render_template("admin/report.html", rows=rows, cat=cat, hub=hub, sort=sort, now=datetime.now(), company=COMPANY, total=sum(r["kes"] * r["stock_qty"] for r in rows))

init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1", port=int(os.environ.get("PORT", "5000")))
