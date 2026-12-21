import os, time, secrets, requests
import psycopg2
from psycopg2.extras import Json
from flask import Flask, request, jsonify, send_from_directory, abort

app = Flask(__name__)
DB = os.environ["DATABASE_URL"]          # Postgres link (Neon/Supabase/Render)
PIN = os.environ.get("ADMIN_PIN", "")     # staff login PIN
TG_TOKEN = os.environ.get("TG_TOKEN")     # Telegram bot token
TG_CHAT = os.environ.get("TG_CHAT")       # operator ki chat/group id
COLLS = {"tests", "settings", "reports", "bookings"}
PUBLIC = {"tests", "settings"}
last = {}


def q(sql, args=(), fetch=False):
    c = psycopg2.connect(DB)
    try:
        with c, c.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall() if fetch else None
    finally:
        c.close()


q("create table if not exists docs(coll text, id text, data jsonb, primary key(coll,id))")


def need_admin():
    if not PIN or not secrets.compare_digest(request.headers.get("X-Pin", ""), PIN):
        time.sleep(1)
        abort(401)


def notify(text):
    if TG_TOKEN and TG_CHAT:
        try:
            requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                          json={"chat_id": TG_CHAT, "text": text}, timeout=8)
        except Exception:
            pass


@app.get("/")
def index():
    return send_from_directory(".", "index.html")


@app.post("/api/login")
def login():
    need_admin()
    return jsonify(ok=1)


@app.get("/api/c/<c>")
def lst(c):
    if c not in COLLS:
        abort(404)
    if c not in PUBLIC:
        need_admin()
    rows = q("select id,data from docs where coll=%s", (c,), True)
    return jsonify([{**d, "_id": i} for i, d in rows])


@app.route("/api/c/<c>/<i>", methods=["PUT", "PATCH", "DELETE"])
def mut(c, i):
    need_admin()
    if c not in COLLS:
        abort(404)
    if request.method == "DELETE":
        q("delete from docs where coll=%s and id=%s", (c, i))
    else:
        d = request.get_json() or {}
        d.pop("_id", None)
        if request.method == "PUT":
            q("insert into docs values(%s,%s,%s) on conflict(coll,id) do update set data=excluded.data",
              (c, i, Json(d)))
        else:
            q("update docs set data=data||%s::jsonb where coll=%s and id=%s", (Json(d), c, i))
    return jsonify(ok=1)


@app.post("/api/booking")
def booking():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0]
    if time.time() - last.get(ip, 0) < 15:
        abort(429)
    last[ip] = time.time()
    d = request.get_json() or {}
    n = str(d.get("name", ""))[:80].strip()
    m = "".join(ch for ch in str(d.get("mobile", "")) if ch.isdigit())[-10:]
    if not n or len(m) < 10:
        abort(400)
    b = {"id": secrets.token_hex(4), "name": n, "mobile": m,
         "date": str(d.get("date", ""))[:10], "home": bool(d.get("home")),
         "tests": [str(t)[:80] for t in (d.get("tests") or [])[:30]],
         "ts": int(time.time() * 1000)}
    q("insert into docs values('bookings',%s,%s)", (b["id"], Json(b)))
    notify(f"🧪 Nayi booking\n{n} · {m}\nDate: {b['date']}\n"
           f"{'🏠 Home collection' if b['home'] else 'Lab visit'}\n"
           f"Tests: {', '.join(b['tests']) or '—'}")
    return jsonify(ok=1)


@app.post("/api/report")
def report():
    d = request.get_json() or {}
    rid, l4 = str(d.get("id", "")).lower()[:20], str(d.get("last4", ""))
    r = q("select data from docs where coll='reports' and id=%s", (rid,), True)
    if r and r[0][0].get("status") == "ready" and len(l4) == 4 and str(r[0][0].get("mobile", "")).endswith(l4):
        return jsonify(r[0][0])
    time.sleep(1)
    abort(404)
