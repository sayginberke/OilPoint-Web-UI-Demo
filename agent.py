"""OilPoint AI asistanları.

İki agent var:
  - Yönetici asistanı: makineler, dolma tahmini, şüpheli dökümler, kullanıcılar, ödül istatistikleri.
  - Kullanıcı asistanı: sadece giriş yapan kullanıcının kendi verileri, ödüller ve kurallar.

Google AI Studio (Gemini) API anahtarı varsa (GEMINI_API_KEY ortam değişkeni ya da gemini_key.txt dosyası)
model araçları (tools) kendisi seçip çağırır (function calling). Anahtar yoksa ya da internet yoksa aynı araçları
anahtar kelimelerle seçen çevrimdışı mod devreye girer.
"""
import json
import os
from datetime import date, datetime, timedelta

POINTS_PER_LITER = 100
FULL_ALERT = 0.80
# AI Studio'daki ücretsiz Flash modeli; hata verirse gemini_model.txt ya da OILPOINT_MODEL ile değiştirin
MODEL = os.environ.get("OILPOINT_MODEL", "gemini-3.5-flash-lite")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _read(name):
    path = os.path.join(BASE_DIR, name)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def api_key():
    key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    return key or _read("gemini_key.txt") or _read("gemini_key.txt.txt") or None


def model_name():
    name = _read("gemini_model.txt") or _read("gemini_model.txt.txt") or MODEL
    return name.strip().replace("models/", "")


# ================================================================ ortak yardımcılar
def _daily_limit(db):
    row = db.execute("SELECT value FROM settings WHERE key = 'daily_limit_l'").fetchone()
    return float(row[0]) if row else 5.0


def _remaining(db, user):
    if user["no_limit"]:
        return None
    start = date.today().isoformat() + "T00:00:00"
    if user["limit_reset_at"] and user["limit_reset_at"] > start:
        start = user["limit_reset_at"]
    used = db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits WHERE user_id = ? AND created_at > ?",
                      (user["id"], start)).fetchone()[0]
    return max(0.0, round(_daily_limit(db) - used, 2))


def _since(days):
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


# ================================================================ yönetici araçları
def tool_overview(db):
    return {
        "total_oil_l": round(db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits").fetchone()[0], 1),
        "deposits": db.execute("SELECT COUNT(*) FROM deposits").fetchone()[0],
        "deposits_last_7_days": db.execute("SELECT COUNT(*) FROM deposits WHERE created_at > ?", (_since(7),)).fetchone()[0],
        "oil_last_7_days_l": round(db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits WHERE created_at > ?", (_since(7),)).fetchone()[0], 1),
        "users": db.execute("SELECT COUNT(*) FROM users WHERE role = 'user'").fetchone()[0],
        "flagged_deposits": db.execute("SELECT COUNT(*) FROM deposits WHERE flagged = 1").fetchone()[0],
        "points_given": db.execute("SELECT COALESCE(SUM(points),0) FROM deposits").fetchone()[0],
        "coupons_used": db.execute("SELECT COUNT(*) FROM redemptions").fetchone()[0],
        "daily_limit_l": _daily_limit(db),
    }


def tool_machine_forecast(db, days=30):
    """Her makine için doluluk ve son günlerin hızına göre %80'e ulaşma tahmini."""
    out = []
    for m in db.execute("SELECT * FROM machines ORDER BY id").fetchall():
        oil_in = db.execute("SELECT COALESCE(SUM(oil_l),0) FROM deposits WHERE machine_id = ? AND created_at > ?",
                            (m["id"], _since(days))).fetchone()[0]
        rate = oil_in / days  # litre/gün
        fill = m["oil_l"] / m["oil_capacity_l"] if m["oil_capacity_l"] else 0
        to_alert = max(0.0, m["oil_capacity_l"] * FULL_ALERT - m["oil_l"])
        if fill >= FULL_ALERT:
            days_left = 0
        elif rate > 0:
            days_left = round(to_alert / rate, 1)
        else:
            days_left = None
        out.append({"machine_id": m["id"], "code": m["code"], "location": m["location"],
                    "oil_l": round(m["oil_l"], 1), "capacity_l": m["oil_capacity_l"], "fill_percent": round(fill * 100),
                    "water_percent": round(100 * m["water_l"] / m["water_capacity_l"]) if m["water_capacity_l"] else 0,
                    "litres_per_day": round(rate, 2), "days_until_collection": days_left,
                    "needs_collection_now": fill >= FULL_ALERT})
    return out


def tool_flagged(db, days=30):
    rows = db.execute("SELECT d.*, u.name, u.email, m.code FROM deposits d JOIN users u ON u.id = d.user_id"
                      " JOIN machines m ON m.id = d.machine_id WHERE d.flagged = 1 AND d.created_at > ?"
                      " ORDER BY d.created_at DESC", (_since(days),)).fetchall()
    per_user = {}
    for r in rows:
        u = per_user.setdefault(r["name"], {"user": r["name"], "email": r["email"], "flagged_count": 0,
                                            "reasons": set(), "last": r["created_at"]})
        u["flagged_count"] += 1
        for code in (r["note"] or "mixed").split(","):
            u["reasons"].add({"mixed": "mostly not oil", "limit": "over daily limit"}.get(code, code))
    users = sorted(per_user.values(), key=lambda u: -u["flagged_count"])
    for u in users:
        u["reasons"] = sorted(u["reasons"])
    return {"days": days, "flagged_deposits": len(rows), "users": users}


def tool_user_activity(db, name=None):
    sql = ("SELECT u.id, u.name, u.email, u.points, u.no_limit, u.limit_reset_at,"
           " (SELECT COALESCE(SUM(oil_l),0) FROM deposits WHERE user_id = u.id) AS total_l,"
           " (SELECT COUNT(*) FROM deposits WHERE user_id = u.id) AS deposits,"
           " (SELECT COUNT(*) FROM deposits WHERE user_id = u.id AND flagged = 1) AS flagged"
           " FROM users u WHERE u.role = 'user'")
    args = []
    if name:
        sql += " AND (u.name LIKE ? OR u.email LIKE ?)"
        args += [f"%{name}%", f"%{name}%"]
    rows = db.execute(sql + " ORDER BY total_l DESC", args).fetchall()
    return [{"name": r["name"], "email": r["email"], "points": r["points"], "total_oil_l": round(r["total_l"], 1),
             "deposits": r["deposits"], "flagged_deposits": r["flagged"],
             "daily_limit": "none" if r["no_limit"] else "on", "left_today_l": _remaining(db, r)} for r in rows]


def tool_reward_stats(db):
    rows = db.execute("SELECT r.*, (SELECT COUNT(*) FROM redemptions WHERE reward_id = r.id) AS used"
                      " FROM rewards r ORDER BY r.cost").fetchall()
    return [{"id": r["id"], "title": r["title"], "title_en": r["title_en"], "sponsor": r["sponsor"], "cost": r["cost"],
             "stock": "unlimited" if r["stock"] is None else r["stock"], "times_redeemed": r["used"],
             "active": bool(r["active"])} for r in rows]


ADMIN_TOOLS = {
    "get_overview": (tool_overview, "Genel sistem özeti: toplam yağ, döküm sayıları, kullanıcılar, işaretli dökümler, dağıtılan puan, kupon sayısı, günlük sınır.", {}),
    "get_machine_forecast": (tool_machine_forecast, "Her makinenin yağ/su tankı doluluğu, günlük yağ hızı ve toplama gerekene (%80) kadar kalan gün tahmini.",
                             {"days": {"type": "integer", "description": "Hız hesabı için bakılacak gün sayısı (varsayılan 30)"}}),
    "get_flagged_deposits": (tool_flagged, "İşaretli (karışık sıvı ya da sınır aşımı) dökümler, kullanıcı bazında gruplanmış.",
                             {"days": {"type": "integer", "description": "Kaç gün geriye bakılsın (varsayılan 30)"}}),
    "get_user_activity": (tool_user_activity, "Kullanıcıların toplam yağı, döküm sayısı, işaretli döküm sayısı, puanı ve günlük sınır durumu. İsimle filtrelenebilir.",
                          {"name": {"type": "string", "description": "İsim ya da e-postanın bir kısmı (boş = herkes)"}}),
    "get_reward_stats": (tool_reward_stats, "Ödüllerin puan fiyatı, stoğu, kaç kez alındığı ve aktif olup olmadığı.", {}),
}


# ================================================================ kullanıcı araçları (sadece kendi verisi)
def tool_my_status(db, user_id):
    u = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    total = db.execute("SELECT COALESCE(SUM(oil_l),0), COUNT(*) FROM deposits WHERE user_id = ?", (user_id,)).fetchone()
    return {"name": u["name"], "points": u["points"], "total_oil_l": round(total[0], 1), "deposits": total[1],
            "left_today_l": _remaining(db, u), "points_per_litre": POINTS_PER_LITER}


def tool_my_rewards(db, user_id):
    pts = db.execute("SELECT points FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    out = []
    for r in db.execute("SELECT * FROM rewards WHERE active = 1 ORDER BY cost").fetchall():
        missing = max(0, r["cost"] - pts)
        out.append({"title": r["title"], "title_en": r["title_en"], "value": r["value"], "sponsor": r["sponsor"],
                    "cost": r["cost"], "stock": "unlimited" if r["stock"] is None else r["stock"],
                    "affordable": missing == 0, "points_missing": missing,
                    "litres_needed": round(missing / POINTS_PER_LITER, 1)})
    return {"my_points": pts, "rewards": out}


def tool_my_history(db, user_id, limit=10):
    rows = db.execute("SELECT d.*, m.code, m.location FROM deposits d JOIN machines m ON m.id = d.machine_id"
                      " WHERE d.user_id = ? ORDER BY d.created_at DESC LIMIT ?", (user_id, int(limit or 10))).fetchall()
    coupons = db.execute("SELECT r.title, c.code, c.created_at FROM redemptions c JOIN rewards r ON r.id = c.reward_id"
                         " WHERE c.user_id = ? ORDER BY c.created_at DESC LIMIT 5", (user_id,)).fetchall()
    return {"deposits": [{"date": r["created_at"], "machine": f'{r["code"]} {r["location"]}', "oil_l": r["oil_l"],
                          "water_or_other_l": r["other_l"], "points": r["points"], "flagged": bool(r["flagged"])} for r in rows],
            "coupons": [dict(c) for c in coupons]}


def machine_needs_collection(m):
    """%80 kuralı: yağ tankı FULL_ALERT oranına ulaştıysa makine yakında boşaltılacak."""
    return bool(m["oil_capacity_l"]) and m["oil_l"] / m["oil_capacity_l"] >= FULL_ALERT


def tool_machines_public(db, user_id=None):
    return [{"code": m["code"], "location": m["location"],
             "status": "almost full, may be collected soon" if machine_needs_collection(m) else "available"}
            for m in db.execute("SELECT * FROM machines ORDER BY id").fetchall()]


def tool_rules(db, user_id=None):
    return {"points_per_litre_pure_oil": POINTS_PER_LITER, "daily_limit_l": _daily_limit(db),
            "mixed_liquid": "The machine separates oil from water and other substances; only the separated pure oil earns points. "
                            "Repeated mixed deposits are flagged for the admin.",
            "how": "Scan your QR code at the machine, the lid opens without touching, pour the oil, points are added instantly. "
                   "The user does not enter an amount; the machine measures it."}


USER_TOOLS = {
    "get_my_status": (tool_my_status, "Kullanıcının puanı, toplam getirdiği yağ, döküm sayısı ve bugün kalan günlük sınırı.", {}),
    "get_rewards_for_me": (tool_my_rewards, "Aktif ödüller; her biri için kullanıcının puanının yetip yetmediği, kaç puan ve kaç litre yağ eksik olduğu.", {}),
    "get_my_history": (tool_my_history, "Kullanıcının son dökümleri ve kuponları.",
                       {"limit": {"type": "integer", "description": "Kaç döküm (varsayılan 10)"}}),
    "get_machines": (tool_machines_public, "Makinelerin yerleri ve kullanılabilir olup olmadığı.", {}),
    "get_rules": (tool_rules, "Puan kuralları, günlük sınır, karışık dökümler ve makinenin nasıl çalıştığı.", {}),
}


# ================================================================ Gemini ile agent döngüsü
SYSTEM = {
    "admin": ("You are OilPoint's operations assistant for the admin (a municipality or the operating company). "
              "OilPoint machines collect used cooking oil from households; users earn points per litre of pure oil and "
              "redeem them for sponsor rewards. Use the tools to look at real data before answering; never invent numbers. "
              "Give short, practical answers with concrete recommendations (which machine to collect first, which user to check, "
              "which reward price to change). Plain text, short lines, no tables, no headings."),
    "user": ("You are OilPoint's friendly assistant for a household user. OilPoint machines collect used cooking oil; "
             "pure oil earns points that can be exchanged for sponsor rewards. You can only see this user's own data through the tools. "
             "Use the tools before answering questions about points, rewards or history; never invent numbers. "
             "Keep answers short and encouraging. Plain text, no tables, no headings."),
}


def _declarations(tools):
    decls = []
    for name, (_f, desc, props) in tools.items():
        d = {"name": name, "description": desc}
        if props:
            d["parameters"] = {"type": "object", "properties": props}
        decls.append(d)
    return decls


def _call(tools, name, args, db, user_id):
    fn = tools[name][0]
    args = {k: v for k, v in dict(args or {}).items() if v not in (None, "")}
    for k, v in list(args.items()):
        if isinstance(v, float) and v.is_integer():
            args[k] = int(v)
    return fn(db, user_id, **args) if tools is USER_TOOLS else fn(db, **args)


def run_gemini(role, messages, db, user_id, lang, client=None):
    from google import genai
    from google.genai import types

    tools = ADMIN_TOOLS if role == "admin" else USER_TOOLS
    if client is None:
        client = genai.Client(api_key=api_key())
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM[role] + (" Answer in Turkish." if lang == "tr" else " Answer in English."),
        tools=[types.Tool(function_declarations=_declarations(tools))],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents = [types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
                for m in messages if m.get("content")]
    used = []
    for _ in range(6):
        resp = client.models.generate_content(model=model_name(), contents=contents, config=config)
        if not resp.candidates or resp.candidates[0].content is None:
            reason = getattr(resp.candidates[0], "finish_reason", "") if resp.candidates else "no candidates"
            raise RuntimeError(f"Gemini boş cevap döndü ({reason})")
        cand = resp.candidates[0].content
        parts = cand.parts or []
        calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        if not calls:
            text = "".join(p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False)).strip()
            return {"reply": text or "…", "tools": used, "mode": "gemini", "model": model_name()}
        contents.append(cand)
        results = []
        for fc in calls:
            used.append(fc.name)
            try:
                out = _call(tools, fc.name, fc.args, db, user_id) if fc.name in tools else {"error": "unknown tool"}
            except Exception as exc:  # aracın hatası modele bildirilir
                out = {"error": str(exc)}
            results.append(types.Part.from_function_response(
                name=fc.name, response={"result": json.loads(json.dumps(out, default=str))}, id=getattr(fc, "id", None)))
        contents.append(types.Content(role="user", parts=results))
    return {"reply": "…", "tools": used, "mode": "gemini"}


# ================================================================ çevrimdışı mod (anahtar yoksa)
def _has(text, *words):
    return any(w in text for w in words)


def _L(v, lang):
    s = f"{v:.1f}"
    return (s if lang == "en" else s.replace(".", ",")) + " L"


def offline_admin(q, db, lang):
    tr = lang == "tr"
    if _has(q, "dol", "full", "topla", "collect", "tank", "makine", "machine"):
        ms = sorted(tool_machine_forecast(db), key=lambda m: (m["days_until_collection"] is None, m["days_until_collection"] or 0))
        lines = []
        for m in ms:
            if m["needs_collection_now"]:
                lines.append(f'{m["code"]} ({m["location"]}): %{m["fill_percent"]} dolu, ' + ("hemen toplanmalı." if tr else "collect now.") if tr
                             else f'{m["code"]} ({m["location"]}): {m["fill_percent"]}% full, collect now.')
            elif m["days_until_collection"] is not None:
                lines.append(f'{m["code"]}: %{m["fill_percent"]} dolu, günde ~{_L(m["litres_per_day"], lang)}, yaklaşık {round(m["days_until_collection"])} gün içinde toplama gerekir.' if tr
                             else f'{m["code"]}: {m["fill_percent"]}% full, ~{_L(m["litres_per_day"], lang)}/day, collection needed in about {round(m["days_until_collection"])} days.')
            else:
                lines.append(f'{m["code"]}: %{m["fill_percent"]} dolu, son 30 günde döküm yok.' if tr else f'{m["code"]}: {m["fill_percent"]}% full, no deposits in 30 days.')
        now = [m["code"] for m in ms if m["needs_collection_now"]]
        if now:
            lines.append(("Öneri: önce " if tr else "Suggestion: collect ") + ", ".join(now) + (" toplansın." if tr else " first."))
        return "\n".join(lines), ["get_machine_forecast"]
    if _has(q, "şüphe", "supheli", "suspicious", "işaret", "isaret", "flag", "hile", "cheat", "karış", "mix"):
        f = tool_flagged(db)
        if not f["users"]:
            return ("Son 30 günde işaretli döküm yok." if tr else "No flagged deposits in the last 30 days."), ["get_flagged_deposits"]
        lines = [f'Son 30 günde {f["flagged_deposits"]} işaretli döküm var:' if tr else f'{f["flagged_deposits"]} flagged deposits in the last 30 days:']
        tr_reason = {"mostly not oil": "çoğu yağ değil", "over daily limit": "günlük sınır aşımı"}
        for u in f["users"][:5]:
            reasons = ", ".join(tr_reason.get(r, r) for r in u["reasons"]) if tr else ", ".join(u["reasons"])
            lines.append(f'- {u["user"]}: {u["flagged_count"]} kez ({reasons})' if tr else f'- {u["user"]}: {u["flagged_count"]} times ({reasons})')
        top = f["users"][0]
        if top["flagged_count"] >= 2:
            lines.append(f'Öneri: {top["user"]} için Kullanıcılar sayfasından günlük sınırı kontrol edin.' if tr
                         else f'Suggestion: check {top["user"]}\'s daily limit on the Users page.')
        return "\n".join(lines), ["get_flagged_deposits"]
    if _has(q, "ödül", "odul", "reward", "kupon", "coupon", "sponsor", "fiyat", "price"):
        rs = tool_reward_stats(db)
        unused = [r for r in rs if r["active"] and r["times_redeemed"] == 0]
        low = [r for r in rs if isinstance(r["stock"], int) and r["stock"] <= 10]
        top = max(rs, key=lambda r: r["times_redeemed"])
        title = (lambda r: r["title"]) if tr else (lambda r: r["title_en"] or r["title"])
        lines = [(f'En çok alınan ödül: {title(top)} ({top["times_redeemed"]} kez).' if tr else f'Most redeemed: {title(top)} ({top["times_redeemed"]} times).')]
        if unused:
            lines.append(("Hiç alınmayanlar: " if tr else "Never redeemed: ") + ", ".join(f'{title(r)} ({r["cost"]})' for r in unused[:4]))
            lines.append("Öneri: bu ödüllerin puanını %20-25 düşürmeyi deneyin." if tr else "Suggestion: try lowering their price by 20-25%.")
        if low:
            lines.append(("Stoğu azalan: " if tr else "Low stock: ") + ", ".join(f'{title(r)} ({r["stock"]})' for r in low))
        return "\n".join(lines), ["get_reward_stats"]
    if _has(q, "kullanıcı", "kullanici", "user", "en çok", "top"):
        us = tool_user_activity(db)[:5]
        lines = ["En çok yağ getiren kullanıcılar:" if tr else "Top recyclers:"]
        lines += [f'- {u["name"]}: {_L(u["total_oil_l"], lang)}, {u["points"]} ' + ("puan" if tr else "points") for u in us]
        return "\n".join(lines), ["get_user_activity"]
    if _has(q, "rapor", "report", "özet", "ozet", "summary", "hafta", "week", "durum", "status"):
        o = tool_overview(db)
        ms = tool_machine_forecast(db)
        full = [m["code"] for m in ms if m["needs_collection_now"]]
        f = tool_flagged(db, 7)
        if tr:
            text = (f'Haftalık özet:\n- Son 7 günde {o["deposits_last_7_days"]} döküm, {_L(o["oil_last_7_days_l"], lang)} yağ toplandı.\n'
                    f'- Toplam {_L(o["total_oil_l"], lang)} yağ, {o["users"]} kullanıcı, {o["coupons_used"]} kupon kullanıldı.\n'
                    f'- Toplanması gereken makineler: {", ".join(full) or "yok"}.\n- Son 7 günde işaretli döküm: {f["flagged_deposits"]}.')
        else:
            text = (f'Weekly summary:\n- Last 7 days: {o["deposits_last_7_days"]} deposits, {_L(o["oil_last_7_days_l"], lang)} of oil.\n'
                    f'- Total {_L(o["total_oil_l"], lang)} of oil, {o["users"]} users, {o["coupons_used"]} coupons used.\n'
                    f'- Machines to collect: {", ".join(full) or "none"}.\n- Flagged deposits in 7 days: {f["flagged_deposits"]}.')
        return text, ["get_overview", "get_machine_forecast", "get_flagged_deposits"]
    return ("Şunları sorabilirsiniz: hangi makine ne zaman dolar, şüpheli kullanıcılar, ödül önerileri, en çok getirenler, haftalık rapor."
            if tr else "You can ask: when machines fill up, suspicious users, reward suggestions, top recyclers, weekly report."), []


def offline_user(q, db, user_id, lang):
    tr = lang == "tr"
    pts_word = "puan" if tr else "points"
    rew = tool_my_rewards(db, user_id)
    title = (lambda r: r["title"]) if tr else (lambda r: r["title_en"] or r["title"])
    for r in rew["rewards"]:  # belirli bir ödülü soruyorsa
        words = [w for w in (r["title"] + " " + (r["title_en"] or "") + " " + r["value"]).lower().split() if len(w) > 3]
        if any(w in q for w in words):
            if r["affordable"]:
                return (f'{title(r)} için puanın yetiyor ({r["cost"]} {pts_word}). Ödül pazarından alabilirsin!' if tr
                        else f'You can already get {title(r)} ({r["cost"]} {pts_word}). Grab it in Rewards!'), ["get_rewards_for_me"]
            return (f'{title(r)} için {r["points_missing"]} {pts_word} eksiğin var, yaklaşık {_L(r["litres_needed"], lang)} temiz yağ yeter.' if tr
                    else f'You need {r["points_missing"]} more {pts_word} for {title(r)}, about {_L(r["litres_needed"], lang)} of clean oil.'), ["get_rewards_for_me"]
    if _has(q, "öner", "oner", "recommend", "hangi ödül", "which reward", "ne alabilirim", "what can i"):
        ok = [r for r in rew["rewards"] if r["affordable"]]
        nxt = next((r for r in rew["rewards"] if not r["affordable"]), None)
        lines = []
        if ok:
            lines.append(("Şu an alabileceklerin: " if tr else "You can get now: ") + ", ".join(f'{title(r)} ({r["cost"]})' for r in ok[-3:]))
        if nxt:
            lines.append(f'Sıradaki hedef: {title(nxt)}, {nxt["points_missing"]} {pts_word} ({_L(nxt["litres_needed"], lang)} yağ) kaldı.' if tr
                         else f'Next goal: {title(nxt)}, {nxt["points_missing"]} {pts_word} ({_L(nxt["litres_needed"], lang)} of oil) to go.')
        return "\n".join(lines), ["get_rewards_for_me"]
    if _has(q, "karış", "karis", "su ", "water", "mix", "kural", "rule", "nasıl", "nasil", "how", "sınır", "sinir", "limit"):
        r = tool_rules(db)
        return (f'1 L saf yağ = {r["points_per_litre_pure_oil"]} puan. Makine yağı sudan ve başka maddelerden ayırır, sadece saf yağ puan kazandırır. '
                f'Günlük sınır {_L(r["daily_limit_l"], lang)}. Miktarı sen girmezsin, makine ölçer.' if tr
                else f'1 L of pure oil = {r["points_per_litre_pure_oil"]} points. The machine separates oil from water and other substances; only pure oil earns points. '
                     f'Daily limit is {_L(r["daily_limit_l"], lang)}. You don\'t enter the amount; the machine measures it.'), ["get_rules"]
    if _has(q, "makine", "machine", "nerede", "where", "yakın", "near"):
        ms = tool_machines_public(db)
        return (("Makineler:\n" if tr else "Machines:\n") + "\n".join(
            f'- {m["code"]} · {m["location"]}' + ((" (yakında boşaltılacak)" if tr else " (to be emptied soon)") if m["status"] != "available" else "")
            for m in ms)), ["get_machines"]
    if _has(q, "geçmiş", "gecmis", "history", "son döküm", "last deposit", "kupon", "coupon"):
        h = tool_my_history(db, user_id, 3)
        if not h["deposits"]:
            return ("Henüz döküm yok." if tr else "No deposits yet."), ["get_my_history"]
        lines = ["Son dökümlerin:" if tr else "Your last deposits:"]
        lines += [f'- {d["date"][:10]} {d["machine"]}: {_L(d["oil_l"], lang)}, +{d["points"]}' for d in h["deposits"]]
        return "\n".join(lines), ["get_my_history"]
    s = tool_my_status(db, user_id)
    nxt = next((r for r in rew["rewards"] if not r["affordable"]), None)
    text = (f'{s["points"]} puanın var, şimdiye kadar {_L(s["total_oil_l"], lang)} yağ getirdin.' if tr
            else f'You have {s["points"]} points and have recycled {_L(s["total_oil_l"], lang)} of oil so far.')
    if nxt:
        text += (f' {title(nxt)} için {nxt["points_missing"]} puan kaldı.' if tr else f' {nxt["points_missing"]} points to go for {title(nxt)}.')
    return text, ["get_my_status", "get_rewards_for_me"]


def ask(role, messages, db, user_id, lang):
    """Ana giriş noktası: Gemini anahtarı varsa onu, yoksa (ya da hata olursa) çevrimdışı modu kullanır."""
    if api_key():
        try:
            return run_gemini(role, messages, db, user_id, lang)
        except Exception as exc:  # internet yoksa vb. çevrimdışı moda düş
            fallback_note = f"{type(exc).__name__}: {exc}"[:300]
            print("[OilPoint] Gemini hatası, çevrimdışı moda geçildi:", fallback_note, flush=True)
        else:
            fallback_note = None
    else:
        fallback_note = None
    q = (messages[-1]["content"] if messages else "").lower()
    if role == "admin":
        reply, used = offline_admin(q, db, lang)
    else:
        reply, used = offline_user(q, db, user_id, lang)
    return {"reply": reply, "tools": used, "mode": "offline", "note": fallback_note}
