#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"М'ясна тарілка на трьох батарів · 1350.00 грн","1":"Шашлик свинний · 100 гр · 90.00 грн","2":"Шашлик яловичий · 100 гр · 120.00 грн","3":"Шашлик курячий (філе) · 100 гр · 70.00 грн","4":"Стейк свинний (згідно ваги) · 100 гр · 100.00 грн","5":"Стейк з яловичини (згідно ваги) · 100 гр · 140.00 грн","6":"Стейк курячий (згідно ваги) · 100 гр · 80.00 грн","7":"Свинні реберця · 100 гр · 80.00 грн","8":"Овочі гриль · 200 гр · 130.00 грн","9":"Домашні ковбаски, мисливські ковбаски, овочі печені, кетчуп · 600 гр · 350.00 грн","10":"Лаваш з сиром, бульба печена, люля-кебаб · 500 гр · 320.00 грн","11":"Лаваш з сиром та помідорами · 150 гр · 100.00 грн","12":"Картопля пюре (відварна) · 150 гр · 50.00 грн","13":"Картопля фрі · 150 гр · 60.00 грн","14":"Рис відварний · 150 гр · 60.00 грн","15":"Картопля по-домашньому · 150 гр · 70.00 грн","16":"Гречка відварна · 150 гр · 55.00 грн","17":"Барбекю · 50 гр · 30.00 грн","18":"Кетчуп · 50 гр · 30.00 грн","19":"Кисло-солодкий · 50 гр · 30.00 грн","20":"Гірчиця · 50 гр · 30.00 грн","21":"Тартар · 50 гр · 30.00 грн","22":"Дитяча паста з фрикадельками · 250 гр · 100.00 грн","23":"Нагетси курячі (згідно ваги) · 100 гр · 55.00 грн","24":"Бургер курячий · 200 гр · 120.00 грн","25":"Піца «Чотири м'яса» · 170.00 грн","26":"Піца «Чотири сири» · 170.00 грн","27":"Морозиво в асортименті · 150 гр · 70.00 грн","28":"Морозиво з фруктами (асорті) · 150 гр · 120.00 грн","29":"Чорнослив з вершками · 150 гр · 120.00 грн","30":"Налисники з сиром · 150 гр · 90.00 грн","31":"Фруктова нарізка · 300 гр · 180.00 грн","32":"Тірамісу · 200 гр · 150.00 грн","33":"Штрудель з морозивом · 250 гр · 120.00 грн","34":"Вареники з вишнею · 300 гр · 100.00","35":"Сирники · 150 гр · 110.00","36":"Гриби білі в сметані · 150 гр · 80.00 грн","37":"Гриби печериці в сметані · 150 гр · 50.00 грн","38":"Яйця бичачі · 150 гр · 75.00 грн","39":"Налисники з ікрою · 150 гр · 60.00 грн","40":"Налисники з м'ясом · 150 гр · 50.00 грн","41":"Язик у вершковому соусі · 150 гр · 70.00 грн","42":"Бограч · 250 гр · 80.00 грн","43":"Борщ з м'ясом · 280 гр · 60.00 грн","44":"Солянка збірна · 300 гр · 60.00 грн","45":"Грибна юшка · 280 гр · 50.00 грн","46":"Карпатський банош · 50.00 грн","47":"Крем-суп грибний · 250 гр · 50.00 грн","48":"Крем-суп з шпинату · 250 гр · 50.00 грн","49":"Крем-суп рибний (сьомга) · 250 гр · 110.00 грн","50":"Крем-суп з лісових грибів · 250 гр · 70.00 грн","51":"Картопля фрі · 150 гр · 25.00 грн","52":"Рис відварний · 150 гр · 40.00 грн","53":"Овочевий гарнір · 100 гр · 50.00 грн","54":"Картопля по домашньому · 150 гр · 40.00 грн","55":"Картопля відварна · 150 гр · 25.00 грн","56":"Гречка відварна · 150 гр · 40.00 грн"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        if guests < 1 or guests > MAX_GUESTS or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        text = (
            "<b>Нове бронювання столика</b>\n"
            "%s\n\n"
            "Ім'я: %s\n"
            "Телефон: %s\n"
            "Дата: %s\n"
            "Час: %s\n"
            "Гостей: %s\n"
            "Коментар: %s"
        ) % tuple(html.escape(str(v)) for v in (SITE_NAME, name, phone, date, time_, guests, comment or "-"))
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
