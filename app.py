"""OilPoint - atık yağ ödül sistemi (yerel demo sürümü).

Çalıştırmak için:  python app.py   ->  http://localhost:5000
"""
import hmac
import io
import math
import os
import random
import secrets
import sqlite3
from datetime import date, datetime
from functools import wraps

import qrcode
import qrcode.image.svg
from flask import (Flask, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, session, url_for)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

import agent
from i18n import LANGS, translate

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "oilpoint.db")

# --- Kurallar ---
POINTS_PER_LITER = 100      # 1 L saf yağ = 100 puan
DEFAULT_DAILY_LIMIT_L = 5.0  # yönetici panelinden değiştirilebilir
FULL_ALERT = 0.80           # tank %80 dolunca "toplama zamanı"

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("OILPOINT_SECRET", "yerel-demo-anahtari")


# ================================================================ veritabanı
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _add_column_if_missing(db, table, column, ddl):
    cols = [r[1] for r in db.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_db():
    """Tabloları oluşturur, eski veritabanını günceller, boşsa örnek verileri ekler."""
    db = sqlite3.connect(DB_PATH)
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    # önceki sürümden kalan veritabanı için
    _add_column_if_missing(db, "users", "no_limit", "no_limit INTEGER NOT NULL DEFAULT 0")
    _add_column_if_missing(db, "users", "limit_reset_at", "limit_reset_at TEXT")
    _add_column_if_missing(db, "rewards", "title_en", "title_en TEXT")
    _add_column_if_missing(db, "rewards", "value_en", "value_en TEXT")
    _add_column_if_missing(db, "machines", "api_key", "api_key TEXT")
    db.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('daily_limit_l', ?)", (str(DEFAULT_DAILY_LIMIT_L),))
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed(db)
    # US-09: anahtarı olmayan her makineye (eski veritabanı dahil) ayrı, rastgele bir gizli anahtar ver
    for (mid,) in db.execute("SELECT id FROM machines WHERE api_key IS NULL OR api_key = ''").fetchall():
        db.execute("UPDATE machines SET api_key = ? WHERE id = ?", (new_machine_key(), mid))
    db.commit()
    db.close()


def new_token():
    return "OP-" + secrets.token_hex(6).upper()


def new_machine_key():
    """Makinenin /api/deposit isteklerinde X-Machine-Key başlığıyla gönderdiği gizli anahtar."""
    return "mk_" + secrets.token_hex(16)


def seed(db):
    now = datetime.now().isoformat(timespec="seconds")
    users = [
        ("Yönetici", "admin@oilpoint.local", "admin123", "admin", 0),
        ("Ayşe Yılmaz", "ayse@oilpoint.local", "1234", "user", 1240),
        ("Mehmet Kaya", "mehmet@oilpoint.local", "1234", "user", 380),
        ("Zeynep Demir", "zeynep@oilpoint.local", "1234", "user", 0),
        ("Can Öztürk", "can@oilpoint.local", "1234", "user", 0),
        ("Elif Arslan", "elif@oilpoint.local", "1234", "user", 0),
        ("Burak Şahin", "burak@oilpoint.local", "1234", "user", 0),
    ]
    for name, email, pw, role, pts in users:
        db.execute("INSERT INTO users (name, email, password_hash, role, qr_token, points, created_at)"
                   " VALUES (?,?,?,?,?,?,?)",
                   (name, email, generate_password_hash(pw), role, new_token(), pts, now))
    machines = [("Makine #03", "Kadıköy Moda", 64), ("Makine #07", "Üsküdar Meydan", 86),
                ("Makine #11", "Acıbadem Pazar", 31), ("Makine #12", "Fenerbahçe Sahil", 92)]
    for code, loc, oil in machines:
        db.execute("INSERT INTO machines (code, location, oil_l, oil_capacity_l, water_l, water_capacity_l)"
                   " VALUES (?,?,?,?,?,?)", (code, loc, oil, 100, 5, 50))
    rewards = [
        ("[SPONSOR] MARKET", "Market alışveriş kuponu", "Grocery shopping voucher", "300 TL", "300 TL", 1500, 40, "alisveris"),
        ("[SPONSOR] KAHVE", "1 orta boy kahve", "1 medium coffee", "Kahve", "Coffee", 200, 120, "yeme-icme"),
        ("ULAŞIM KARTI", "Ulaşım kartına bakiye", "Transit card top-up", "100 TL", "100 TL", 800, 60, "ulasim"),
        ("[SPONSOR] ONLINE", "Online alışveriş indirimi", "Online shopping discount", "150 TL", "150 TL", 900, 50, "alisveris"),
        ("[SPONSOR] RESTORAN", "Restoranda hesap indirimi", "Restaurant bill discount", "%20", "20%", 400, 80, "yeme-icme"),
        ("[SPONSOR] SİNEMA", "Sinema bileti, iki kişilik", "Cinema tickets for two", "2 bilet", "2 tickets", 600, 30, "eglence"),
        ("BELEDİYE", "Su faturası indirimi", "Water bill discount", "100 TL", "100 TL", 700, 100, "belediye"),
        ("BAĞIŞ", "Senin adına fidan dikilsin", "A tree planted in your name", "1 fidan", "1 tree", 300, None, "belediye"),
    ]
    for r in rewards:
        db.execute("INSERT INTO rewards (sponsor, title, title_en, value, value_en, cost, stock, category)"
                   " VALUES (?,?,?,?,?,?,?,?)", r)
    # Demo için son bir ayın örnek dökümleri (sabit tohumla, her kurulumda aynı)
    rng = random.Random(481)
    user_ids = [r[0] for r in db.execute("SELECT id FROM users WHERE role = 'user'")]
    for _ in range(48):
        uid = rng.choice(user_ids)
        mixed = rng.random() < 0.15
        total = round(rng.uniform(0.4, 1.6), 1)
        oil = round(total * (0.3 if mixed else 1.0), 2)
        pts = int(round(oil * POINTS_PER_LITER))
        db.execute("INSERT INTO deposits (user_id, machine_id, oil_l, other_l, points, flagged, note, created_at)"
                   " VALUES (?,?,?,?,?,?,?,?)",
                   (uid, rng.randint(1, 4), oil, round(total - oil, 2), pts, 1 if mixed else 0,
                    "mixed" if mixed else None,
                    f"2026-12-{rng.randint(1, 20):02d}T{rng.randint(9, 21):02d}:{rng.randint(0, 59):02d}:00"))
        if uid not in (2, 3):  # Ayşe ve Mehmet'in bakiyesi sabit kalsın
            db.execute("UPDATE users SET points = points + ? WHERE id = ?", (pts, uid))
    for uid, rid, code in [(4, 2, "OIL-3F9A1C"), (5, 7, "OIL-77B0E2"), (6, 8, "OIL-A41D5B")]:
        db.execute("INSERT INTO redemptions (user_id, reward_id, code, created_at) VALUES (?,?,?,?)",
                   (uid, rid, code, "2026-12-18T12:00:00"))


# ================================================================ dil, tema, yardımcılar
def lang():
    return session.get("lang", "tr")


def t(key, **kwargs):
    return translate(key, lang(), **kwargs)


def current_user():
    uid = session.get("user_id")
    if uid is None:
        return None
    if "me" not in g:
        g.me = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    return g.me


def daily_limit():
    row = get_db().execute("SELECT value FROM settings WHERE key = 'daily_limit_l'").fetchone()
    return float(row[0]) if row else DEFAULT_DAILY_LIMIT_L


def used_today(user):
    """Bugün puana sayılan yağ (yönetici sıfırladıysa sıfırlamadan sonrası)."""
    start = date.today().isoformat() + "T00:00:00"
    if user["limit_reset_at"] and user["limit_reset_at"] > start:
        # sıfırlama mikrosaniyeli saklanır; aynı saniyedeki eski dökümler sayılmaz
        start = user["limit_reset_at"]
    return get_db().execute("SELECT COALESCE(SUM(oil_l), 0) FROM deposits WHERE user_id = ? AND created_at > ?",
                            (user["id"], start)).fetchone()[0]


def remaining_today(user):
    """Kalan sınır; sınırsız kullanıcı için None."""
    if user["no_limit"]:
        return None
    return max(0.0, round(daily_limit() - used_today(user), 2))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            return redirect(url_for("login"))
        if user["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapped


DROP_ICON = Markup('<span class="drop" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" '
                   'stroke="#1E3A2B" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
                   '<path d="M12 3c3 4 6 7.5 6 11a6 6 0 0 1-12 0c0-3.5 3-7 6-11z"/></svg></span>')

CATEGORIES = ["alisveris", "yeme-icme", "ulasim", "eglence", "belediye"]


def note_text(note):
    if not note:
        return ""
    return ", ".join(t("note_" + code) for code in note.split(",") if code)


def rtitle(r):
    return (r["title_en"] or r["title"]) if lang() == "en" else r["title"]


def rvalue(r):
    return (r["value_en"] or r["value"]) if lang() == "en" else r["value"]


@app.context_processor
def inject_globals():
    return {"me": current_user(), "points_per_liter": POINTS_PER_LITER, "drop": DROP_ICON,
            "t": t, "lang": lang(), "theme": session.get("theme", "light"), "note_text": note_text,
            "rtitle": rtitle, "rvalue": rvalue, "daily_limit": daily_limit()}


@app.template_filter("tr_num")
def tr_num(value):
    n = int(value)
    return f"{n:,}" if lang() == "en" else f"{n:,}".replace(",", ".")


@app.template_filter("litre")
def litre(value):
    s = f"{value:.1f}"
    return (s if lang() == "en" else s.replace(".", ",")) + " L"


@app.template_filter("tarih")
def tarih(value):
    try:
        d = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    return d.strftime("%d %b %Y %H:%M") if lang() == "en" else d.strftime("%d.%m.%Y %H:%M")


@app.route("/dil/<code>")
def set_lang(code):
    if code in LANGS:
        session["lang"] = code
    return redirect(request.referrer or url_for("index"))


@app.route("/tema")
def toggle_theme():
    session["theme"] = "light" if session.get("theme") == "dark" else "dark"
    return redirect(request.referrer or url_for("index"))


# ================================================================ döküm mantığı
MAX_DEPOSIT_L = 20.0  # tek dökümde kabul edilen en fazla toplam sıvı


def parse_measurement(oil, other):
    """Makine ölçümünü doğrular. Negatif, sayı olmayan ya da toplamı 20 L'yi geçen
    değerlerde ValueError fırlatır; geçerliyse (yağ, diğer) litre döner."""
    values = []
    for v in (oil, other):
        if isinstance(v, bool) or v is None:
            raise ValueError("not a number")
        if isinstance(v, str):
            v = v.strip().replace(",", ".")
        v = float(v)  # sayı değilse ValueError / TypeError
        if math.isnan(v) or math.isinf(v) or v < 0:
            raise ValueError("invalid amount")
        values.append(round(v, 2))
    if values[0] + values[1] > MAX_DEPOSIT_L:
        raise ValueError("too much liquid")
    return values[0], values[1]


def calculate_points(user, oil_l):
    """Sadece puan hesabı (kayıt yok): sınır uygulanmış sayılan yağ ve puan."""
    remaining = remaining_today(user)
    counted = oil_l if remaining is None else min(oil_l, remaining)
    return counted, int(round(counted * POINTS_PER_LITER)), remaining


def process_deposit(qr_token, machine_id, oil_l, other_l):
    """Makineden gelen ölçümü işler. Makine saf yağı (oil_l) ve yağ olmayan sıvıyı
    (other_l, su ya da yabancı madde) ayrı ölçer. Sadece saf yağ puan kazandırır."""
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE qr_token = ?", (qr_token,)).fetchone()
    if user is None:
        return {"ok": False, "error": t("msg_qr_unknown")}
    machine = db.execute("SELECT * FROM machines WHERE id = ?", (machine_id,)).fetchone()
    if machine is None:
        return {"ok": False, "error": t("msg_no_machine")}

    oil_l = max(0.0, round(float(oil_l), 2))
    other_l = max(0.0, round(float(other_l), 2))
    counted, points, remaining = calculate_points(user, oil_l)

    notes = []
    if other_l > oil_l:
        notes.append("mixed")
    if counted < oil_l:
        notes.append("limit")
    note = ",".join(notes) or None

    db.execute("INSERT INTO deposits (user_id, machine_id, oil_l, other_l, points, flagged, note, created_at)"
               " VALUES (?,?,?,?,?,?,?,?)",
               (user["id"], machine_id, oil_l, other_l, points, 1 if notes else 0, note,
                # mikrosaniyeli: "bugünü sıfırla"dan hemen sonraki döküm de günlük kullanıma sayılsın
                datetime.now().isoformat(timespec="microseconds")))
    db.execute("UPDATE users SET points = points + ? WHERE id = ?", (points, user["id"]))
    db.execute("UPDATE machines SET oil_l = MIN(oil_capacity_l, oil_l + ?), water_l = MIN(water_capacity_l, water_l + ?)"
               " WHERE id = ?", (oil_l, other_l, machine_id))
    db.commit()
    balance = db.execute("SELECT points FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
    return {"ok": True, "user": user["name"], "oil_l": oil_l, "other_l": other_l, "counted_l": counted,
            "points": points, "balance": balance, "flagged": bool(notes), "note": note_text(note),
            "remaining_before": remaining}


# ================================================================ giriş / kayıt
@app.route("/")
def index():
    user = current_user()
    if user is None:
        return redirect(url_for("login"))
    return redirect(url_for("admin") if user["role"] == "admin" else url_for("dashboard"))


@app.route("/giris", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            keep = {k: session[k] for k in ("lang", "theme") if k in session}
            session.clear()
            session.update(keep)
            session["user_id"] = user["id"]
            return redirect(url_for("index"))
        flash(t("msg_bad_login"), "error")
    return render_template("login.html")


@app.route("/kayit", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not name or not email or len(password) < 4:
            flash(t("msg_fill_all"), "error")
        else:
            db = get_db()
            try:
                db.execute("INSERT INTO users (name, email, password_hash, role, qr_token, points, created_at)"
                           " VALUES (?,?,?,?,?,0,?)",
                           (name, email, generate_password_hash(password), "user", new_token(),
                            datetime.now().isoformat(timespec="seconds")))
                db.commit()
            except sqlite3.IntegrityError:
                flash(t("msg_email_taken"), "error")
            else:
                flash(t("msg_registered"), "ok")
                return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/cikis")
def logout():
    keep = {k: session[k] for k in ("lang", "theme") if k in session}
    session.clear()
    session.update(keep)
    return redirect(url_for("login"))


# ================================================================ kullanıcı sayfaları
@app.route("/panel")
@login_required
def dashboard():
    db = get_db()
    me = current_user()
    rows = db.execute("SELECT d.*, m.code, m.location FROM deposits d JOIN machines m ON m.id = d.machine_id"
                      " WHERE d.user_id = ? ORDER BY d.created_at DESC LIMIT 5", (me["id"],)).fetchall()
    # US-12: sınır yüzünden puan kazandırmayan yağ = dökülen saf yağ - puana sayılan yağ (puan / 100)
    deposits = []
    for d in rows:
        unpaid = 0.0
        if d["note"] and "limit" in d["note"].split(","):
            unpaid = max(0.0, round(d["oil_l"] - d["points"] / POINTS_PER_LITER, 2))
        deposits.append({**dict(d), "unpaid_l": unpaid})
    total = db.execute("SELECT COALESCE(SUM(oil_l),0), COUNT(*) FROM deposits WHERE user_id = ?", (me["id"],)).fetchone()
    coupon = db.execute("SELECT c.*, r.title, r.title_en, r.sponsor FROM redemptions c JOIN rewards r ON r.id = c.reward_id"
                        " WHERE c.user_id = ? ORDER BY c.created_at DESC LIMIT 1", (me["id"],)).fetchone()
    nxt = db.execute("SELECT * FROM rewards WHERE active = 1 AND cost > ? ORDER BY cost LIMIT 1", (me["points"],)).fetchone()
    progress = int(100 * me["points"] / nxt["cost"]) if nxt else 100
    return render_template("dashboard.html", deposits=deposits, total_l=total[0], count=total[1],
                           coupon=coupon, next_reward=nxt, progress=progress, remaining=remaining_today(me))


@app.route("/gecmis")
@login_required
def history():
    rows = get_db().execute("SELECT d.*, m.code, m.location FROM deposits d JOIN machines m ON m.id = d.machine_id"
                            " WHERE d.user_id = ? ORDER BY d.created_at DESC", (current_user()["id"],)).fetchall()
    return render_template("history.html", rows=rows)


@app.route("/qr.svg")
@login_required
def my_qr():
    img = qrcode.make(current_user()["qr_token"], image_factory=qrcode.image.svg.SvgPathImage, box_size=12)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), mimetype="image/svg+xml")


@app.route("/odul-pazari")
@login_required
def rewards():
    cat = request.args.get("kategori", "")
    sql, args = "SELECT * FROM rewards WHERE active = 1", []
    if cat in CATEGORIES:
        sql += " AND category = ?"
        args.append(cat)
    items = get_db().execute(sql + " ORDER BY cost", args).fetchall()
    return render_template("rewards.html", items=items, categories=CATEGORIES, cat=cat)


@app.route("/odul/<int:reward_id>/al", methods=["POST"])
@login_required
def redeem(reward_id):
    db = get_db()
    me = current_user()
    reward = db.execute("SELECT * FROM rewards WHERE id = ? AND active = 1", (reward_id,)).fetchone()
    if reward is None:
        abort(404)
    if request.form.get("confirm") != "1":
        # US-10: onay penceresinden gelmeyen istek puan harcamaz
        flash(t("msg_confirm_needed"), "error")
    elif me["points"] < reward["cost"]:
        flash(t("msg_not_enough"), "error")
    elif reward["stock"] is not None and reward["stock"] <= 0:
        flash(t("msg_sold_out"), "error")
    else:
        code = "OIL-" + secrets.token_hex(3).upper()
        db.execute("UPDATE users SET points = points - ? WHERE id = ?", (reward["cost"], me["id"]))
        if reward["stock"] is not None:
            db.execute("UPDATE rewards SET stock = stock - 1 WHERE id = ?", (reward_id,))
        db.execute("INSERT INTO redemptions (user_id, reward_id, code, created_at) VALUES (?,?,?,?)",
                   (me["id"], reward_id, code, datetime.now().isoformat(timespec="seconds")))
        db.commit()
        flash(t("msg_redeemed", reward=rtitle(reward), code=code), "ok")
        return redirect(url_for("coupons"))
    return redirect(url_for("rewards"))


@app.route("/makineler")
@login_required
def machines():
    """US-11: kullanıcıya makinelerin yeri ve durumu (harita yok, internetsiz çalışır)."""
    rows = [{"code": m["code"], "location": m["location"], "soon": agent.machine_needs_collection(m)}
            for m in get_db().execute("SELECT * FROM machines ORDER BY id").fetchall()]
    return render_template("machines.html", machines=rows)


@app.route("/kuponlarim")
@login_required
def coupons():
    items = get_db().execute("SELECT c.*, r.title, r.title_en, r.sponsor, r.value, r.value_en FROM redemptions c"
                             " JOIN rewards r ON r.id = c.reward_id WHERE c.user_id = ? ORDER BY c.created_at DESC",
                             (current_user()["id"],)).fetchall()
    return render_template("coupons.html", items=items)


# ================================================================ yönetici sayfaları
def machine_rows():
    rows = []
    for m in get_db().execute("SELECT * FROM machines ORDER BY id").fetchall():
        fill = m["oil_l"] / m["oil_capacity_l"] if m["oil_capacity_l"] else 0
        wfill = m["water_l"] / m["water_capacity_l"] if m["water_capacity_l"] else 0
        rows.append({**dict(m), "fill": int(round(fill * 100)), "wfill": int(round(wfill * 100)),
                     "full": fill >= FULL_ALERT or wfill >= FULL_ALERT})
    return rows


@app.route("/yonetici")
@admin_required
def admin():
    db = get_db()
    month = date.today().strftime("%Y-%m")
    stats = {
        "oil": db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits").fetchone()[0],
        "users": db.execute("SELECT COUNT(DISTINCT user_id) FROM deposits WHERE substr(created_at,1,7) = ?", (month,)).fetchone()[0],
        "points": db.execute("SELECT COALESCE(SUM(points),0) FROM deposits").fetchone()[0],
        "coupons": db.execute("SELECT COUNT(*) FROM redemptions").fetchone()[0],
    }
    flagged = db.execute("SELECT d.*, u.name, m.code FROM deposits d JOIN users u ON u.id = d.user_id"
                         " JOIN machines m ON m.id = d.machine_id WHERE d.flagged = 1 ORDER BY d.created_at DESC LIMIT 4").fetchall()
    recent = db.execute("SELECT d.*, u.name, m.code FROM deposits d JOIN users u ON u.id = d.user_id"
                        " JOIN machines m ON m.id = d.machine_id ORDER BY d.created_at DESC LIMIT 5").fetchall()
    return render_template("admin/overview.html", stats=stats, machines=machine_rows(), flagged=flagged, recent=recent)


@app.route("/yonetici/makineler")
@admin_required
def admin_machines():
    return render_template("admin/machines.html", machines=machine_rows())


@app.route("/yonetici/makine/<int:machine_id>/bosalt", methods=["POST"])
@admin_required
def empty_machine(machine_id):
    db = get_db()
    db.execute("UPDATE machines SET oil_l = 0, water_l = 0 WHERE id = ?", (machine_id,))
    db.commit()
    flash(t("msg_emptied"), "ok")
    return redirect(request.referrer or url_for("admin_machines"))


@app.route("/yonetici/dokumler")
@admin_required
def admin_deposits():
    only_flagged = request.args.get("filtre") == "isaretli"
    sql = ("SELECT d.*, u.name, m.code FROM deposits d JOIN users u ON u.id = d.user_id"
           " JOIN machines m ON m.id = d.machine_id")
    if only_flagged:
        sql += " WHERE d.flagged = 1"
    rows = get_db().execute(sql + " ORDER BY d.created_at DESC LIMIT 200").fetchall()
    return render_template("admin/deposits.html", rows=rows, only_flagged=only_flagged)


@app.route("/yonetici/kullanicilar")
@admin_required
def admin_users():
    db = get_db()
    users = []
    for u in db.execute("SELECT * FROM users WHERE role = 'user' ORDER BY name").fetchall():
        total = db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits WHERE user_id = ?", (u["id"],)).fetchone()[0]
        users.append({**dict(u), "total_l": total, "today_l": used_today(u), "remaining": remaining_today(u)})
    users.sort(key=lambda u: u["total_l"], reverse=True)
    return render_template("admin/users.html", users=users)


@app.route("/yonetici/sinir", methods=["POST"])
@admin_required
def set_daily_limit():
    try:
        value = float(request.form.get("limit", "").replace(",", "."))
        if value <= 0:
            raise ValueError
    except ValueError:
        flash(t("msg_bad_amount"), "error")
    else:
        db = get_db()
        db.execute("UPDATE settings SET value = ? WHERE key = 'daily_limit_l'", (str(round(value, 1)),))
        db.commit()
        flash(t("msg_limit_saved"), "ok")
    return redirect(url_for("admin_users"))


@app.route("/yonetici/kullanici/<int:user_id>/sinir/<action>", methods=["POST"])
@admin_required
def user_limit(user_id, action):
    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    if action == "kaldir":
        db.execute("UPDATE users SET no_limit = 1 WHERE id = ?", (user_id,))
        flash(t("msg_limit_removed", name=user["name"]), "ok")
    elif action == "ac":
        db.execute("UPDATE users SET no_limit = 0 WHERE id = ?", (user_id,))
        flash(t("msg_limit_enabled", name=user["name"]), "ok")
    elif action == "sifirla":
        db.execute("UPDATE users SET limit_reset_at = ? WHERE id = ?",
                   (datetime.now().isoformat(timespec="microseconds"), user_id))
        flash(t("msg_limit_reset", name=user["name"]), "ok")
    else:
        abort(404)
    db.commit()
    return redirect(url_for("admin_users"))


@app.route("/yonetici/oduller")
@admin_required
def admin_rewards():
    rows = get_db().execute("SELECT * FROM rewards ORDER BY active DESC, cost").fetchall()
    return render_template("admin/rewards.html", rows=rows, categories=CATEGORIES)


@app.route("/yonetici/odul-ekle", methods=["POST"])
@admin_required
def add_reward():
    f = request.form
    try:
        cost = int(f.get("cost", 0))
        stock = int(f["stock"]) if f.get("stock") else None
    except ValueError:
        flash(t("msg_numbers"), "error")
        return redirect(url_for("admin_rewards"))
    if not f.get("title") or cost <= 0:
        flash(t("msg_reward_bad"), "error")
    else:
        db = get_db()
        db.execute("INSERT INTO rewards (sponsor, title, title_en, value, value_en, cost, stock, category)"
                   " VALUES (?,?,?,?,?,?,?,?)",
                   (f.get("sponsor") or "SPONSOR", f["title"], f.get("title_en") or None, f.get("value") or "",
                    f.get("value") or None, cost, stock, f.get("category") if f.get("category") in CATEGORIES else "alisveris"))
        db.commit()
        flash(t("msg_reward_added"), "ok")
    return redirect(url_for("admin_rewards"))


@app.route("/yonetici/odul/<int:reward_id>/durum", methods=["POST"])
@admin_required
def toggle_reward(reward_id):
    db = get_db()
    db.execute("UPDATE rewards SET active = 1 - active WHERE id = ?", (reward_id,))
    db.commit()
    return redirect(url_for("admin_rewards"))


# ================================================================ AI asistanları
@app.route("/yonetici/asistan")
@admin_required
def admin_assistant():
    return render_template("admin/assistant.html", ai_on=bool(agent.api_key()))


@app.route("/api/asistan", methods=["POST"])
@login_required
def api_assistant():
    """Sohbet geçmişini alır, rolüne göre (yönetici/kullanıcı) agent'a sorar."""
    me = current_user()
    data = request.get_json(silent=True) or {}
    messages = [{"role": m.get("role"), "content": str(m.get("content", ""))[:1000]}
                for m in data.get("messages", [])[-12:] if m.get("role") in ("user", "assistant")]
    if not messages or messages[-1]["role"] != "user":
        return jsonify({"error": "no question"}), 400
    role = "admin" if me["role"] == "admin" else "user"
    result = agent.ask(role, messages, get_db(), me["id"], lang())
    result["tool_labels"] = [t("tool_" + name) for name in result.get("tools", [])]
    return jsonify(result)


# ================================================================ makine simülatörü
@app.route("/makine", methods=["GET", "POST"])
@admin_required
def simulator():
    """Gerçek makinenin yerine ölçümü elle girmeye ve puanı hesaplamaya yarar (sadece yönetici)."""
    db = get_db()
    result = None
    form = request.form.to_dict()
    if request.method == "POST":
        try:
            oil, other = parse_measurement(form.get("oil_l", "0"), form.get("other_l", "0"))
            machine_id = int(form.get("machine_id", 1))
        except (TypeError, ValueError):
            result = {"ok": False, "error": t("msg_bad_amount")}
        else:
            result = process_deposit(form.get("qr_token", ""), machine_id, oil, other)
    users = []
    for u in db.execute("SELECT * FROM users WHERE role = 'user' ORDER BY name").fetchall():
        rem = remaining_today(u)
        users.append({"name": u["name"], "qr_token": u["qr_token"], "remaining": "" if rem is None else rem})
    machines = db.execute("SELECT * FROM machines ORDER BY id").fetchall()
    return render_template("machine.html", users=users, machines=machines, result=result, form=form)


@app.route("/api/deposit", methods=["POST"])
def api_deposit():
    """Gerçek makine (Arduino + Python köprüsü) buraya JSON gönderir:
    başlık  X-Machine-Key: <makinenin anahtarı>
    gövde   {"machine_id": 1, "qr_token": "OP-...", "oil_l": 0.8, "other_l": 0.1}
    Anahtar yoksa, yanlışsa ya da başka makineye aitse 401 döner ve hiçbir şey kaydedilmez."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = {}
    # 1) kimlik: anahtar bu makineye mi ait?
    key = request.headers.get("X-Machine-Key", "")
    try:
        machine_id = int(data.get("machine_id"))
    except (TypeError, ValueError):
        machine_id = None
    machine = None
    if machine_id is not None:
        machine = get_db().execute("SELECT id, api_key FROM machines WHERE id = ?", (machine_id,)).fetchone()
    if not key or machine is None or not machine["api_key"] \
            or not hmac.compare_digest(key.encode(), machine["api_key"].encode()):
        return jsonify({"ok": False, "error": "unauthorized machine"}), 401
    # 2) ölçüm: negatif, sayı olmayan ya da toplamı 20 L'yi geçen değerler reddedilir
    if "oil_l" not in data:
        return jsonify({"ok": False, "error": "invalid measurement"}), 400
    try:
        oil, other = parse_measurement(data.get("oil_l"), data.get("other_l", 0))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid measurement"}), 400
    result = process_deposit(str(data.get("qr_token", "")), machine_id, oil, other)
    return jsonify(result), (200 if result["ok"] else 400)


init_db()

if __name__ == "__main__":
    app.run(debug=False, port=5000)
