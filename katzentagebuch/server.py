"""Katzentagebuch: kleiner Server ohne Zusatzpakete.
Daten: /data/katzen.db (SQLite), Fotos: /data/photos/*.jpg"""
import hashlib, hmac, http.client, json, os, secrets, re, sqlite3, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode

from export import make_csv, make_pdf

DATA = Path(os.environ.get("KATZEN_DATA", "/data"))
PHOTOS = DATA / "photos"
WEB = Path(__file__).parent / "web"
# Port 8099: nur Home Assistant selbst (Ingress) darf zugreifen, dort ist die Anmeldung.
ALLOWED = set(os.environ.get("KATZEN_ALLOW", "172.30.32.2").split(","))
# Port 8098: direkte Web-App, geschützt mit dem Passwort aus der Konfiguration.
DIRECT = 8098
# Früher von Hand installierte App, aus der einmalig Daten übernommen werden können.
OLD = os.environ.get("KATZEN_ALT", "local-katzentagebuch:8098")
try:
    PASSWORD = json.loads((DATA / "options.json").read_text()).get("passwort") or ""
except (OSError, ValueError):
    PASSWORD = ""
MAX_JSON, MAX_PHOTO = 200_000, 10_000_000
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
PHOTO = re.compile(r"[0-9a-f]{32}\.jpg")

PHOTOS.mkdir(parents=True, exist_ok=True)
lock = threading.Lock()
login_lock = threading.Lock()
tickets = {}  # kurzlebige Export-Links: Schlüssel -> gültig bis
_secret = DATA / "secret"
if not _secret.exists():
    _secret.write_text(secrets.token_hex(32))
    _secret.chmod(0o600)
# Neues Passwort bedeutet: alle Geräte müssen sich neu anmelden.
TOKEN = hmac.new(_secret.read_text().encode(), PASSWORD.encode(), hashlib.sha256).hexdigest()
db = sqlite3.connect(DATA / "katzen.db", check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS docs(kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind, id))")
db.execute("CREATE TABLE IF NOT EXISTS meta(rev INTEGER)")
if not db.execute("SELECT 1 FROM meta").fetchone():
    db.execute("INSERT INTO meta VALUES(0)")
# Startkategorien für Aufgaben, nur beim allerersten Mal. Danach frei änderbar.
if not db.execute("SELECT 1 FROM docs WHERE kind='seed'").fetchone():
    for i, n in (("g-klo", "Katzenklo"), ("g-med", "Medikamente"), ("g-pflege", "Pflege")):
        db.execute("INSERT OR IGNORE INTO docs VALUES('g',?,?)", (i, json.dumps({"id": i, "name": n}, ensure_ascii=False)))
    db.execute("INSERT INTO docs VALUES('seed','g','1')")
db.commit()


def is_date(s):
    try:
        time.strptime(s, "%Y-%m-%d")
        return len(s) == 10
    except (TypeError, ValueError):
        return False


def text(s, n):
    return isinstance(s, str) and len(s) <= n


def valid(kind, id_, v):
    if kind == "names":
        return isinstance(v, list) and len(v) == 2 and all(text(n, 20) and n for n in v)
    if not isinstance(v, dict) or v.get("id") != id_:
        return False
    if kind == "e":
        return (set(v) == {"id", "date", "cat", "sy", "note", "photos"} and is_date(v["date"])
                and type(v["cat"]) is int and v["cat"] in (0, 1) and text(v["note"], 5000)
                and isinstance(v["sy"], dict) and len(v["sy"]) <= 30
                and all(text(k, 100) and type(n) is int and n in (1, 2, 3) for k, n in v["sy"].items())
                and isinstance(v["photos"], list) and len(v["photos"]) <= 50
                and all(isinstance(p, str) and PHOTO.fullmatch(p) for p in v["photos"]))
    if kind == "g":
        return set(v) == {"id", "name"} and text(v["name"], 60) and bool(v["name"])
    if kind == "d":  # abgehakt: "date" ist der geplante Tag, "on"/"at" wann es wirklich war
        return (set(v) == {"id", "t", "date", "slot", "on", "at"} and isinstance(v["t"], str) and bool(ID.fullmatch(v["t"]))
                and is_date(v["date"]) and is_date(v["on"]) and type(v["slot"]) is int and 0 <= v["slot"] <= 2
                and isinstance(v["at"], str) and bool(re.fullmatch(r"(\d\d:\d\d)?", v["at"])))
    if kind == "t":
        return (set(v) == {"id", "name", "g", "cat", "kind", "n", "wd", "slots", "start", "end", "note", "off"}
                and text(v["name"], 200) and bool(v["name"]) and text(v["g"], 64) and text(v["note"], 2000)
                and type(v["cat"]) is int and v["cat"] in (0, 1, 2) and v["kind"] in ("day", "days", "week", "months", "once")
                and type(v["n"]) is int and 1 <= v["n"] <= 365 and type(v["slots"]) is int and 1 <= v["slots"] <= 3
                and isinstance(v["wd"], list) and all(type(x) is int and 0 <= x <= 6 for x in v["wd"])
                and (v["kind"] != "week" or bool(v["wd"])) and type(v["off"]) is bool and is_date(v["start"])
                and (v["end"] is None or (is_date(v["end"]) and v["end"] >= v["start"])))
    return (set(v) == {"id", "cat", "name", "start", "end"} and type(v["cat"]) is int
            and v["cat"] in (0, 1, 2) and text(v["name"], 200) and is_date(v["start"])
            and (v["end"] is None or (is_date(v["end"]) and v["end"] >= v["start"])))


def state():
    with lock:
        rows = db.execute("SELECT kind, body FROM docs").fetchall()
        rev = db.execute("SELECT rev FROM meta").fetchone()[0]
    out = {"rev": rev, "names": ["Katze 1", "Katze 2"], "e": [], "f": [], "t": [], "g": [], "d": []}
    for kind, body in rows:
        if kind == "names":
            out["names"] = json.loads(body)
        elif kind in out:
            out[kind].append(json.loads(body))
    return out


def write(kind, id_, v):
    with lock, db:
        if v is None:
            db.execute("DELETE FROM docs WHERE kind=? AND id=?", (kind, id_))
        else:
            db.execute("INSERT OR REPLACE INTO docs VALUES(?,?,?)", (kind, id_, json.dumps(v, ensure_ascii=False)))
        db.execute("UPDATE meta SET rev=rev+1")


def import_old(password):
    """Übernimmt alles aus der alten App. Nur wenn hier noch nichts eingetragen ist."""
    if state()["e"] or state()["f"]:
        return 409, {}
    con = http.client.HTTPConnection(OLD, timeout=20)
    try:
        con.request("POST", "/login", urlencode({"passwort": password}), {"Content-Type": "application/x-www-form-urlencoded"})
        r = con.getresponse()
        r.read()
        cookie = (r.getheader("Set-Cookie") or "").split(";")[0]
        if r.status != 303 or not cookie:
            return 403, {}

        def get(path):
            con.request("GET", path, headers={"Cookie": cookie})
            r = con.getresponse()
            body = r.read()
            if r.status != 200:
                raise OSError(path)
            return body

        old = json.loads(get("/api/state"))
        docs = [("names", "names", old["names"])] + [(k, d["id"], d) for k in ("e", "f") for d in old[k]]
        if not all(ID.fullmatch(i) and valid(k, i, v) for k, i, v in docs):
            raise ValueError("unerwartete Daten")
        photos = {p for d in old["e"] for p in d["photos"]}
        for p in photos:
            body = get("/api/photos/" + p)
            if not body.startswith(b"\xff\xd8\xff"):
                raise ValueError("Foto beschädigt")
            (PHOTOS / p).write_bytes(body)
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as err:
        print("Übernahme fehlgeschlagen:", err)
        return 502, {}
    finally:
        con.close()
    with lock, db:  # alles oder nichts
        if db.execute("SELECT 1 FROM docs WHERE kind IN ('e','f')").fetchone():
            return 409, {}
        db.executemany("INSERT OR REPLACE INTO docs VALUES(?,?,?)", [(k, i, json.dumps(v, ensure_ascii=False)) for k, i, v in docs])
        db.execute("UPDATE meta SET rev=rev+1")
    return 200, {"e": len(old["e"]), "f": len(old["f"]), "photos": len(photos)}


def load_photo(name):
    f = PHOTOS / name
    return f.read_bytes() if f.is_file() else None


def new_ticket():
    now = time.time()
    with lock:
        for t in [t for t, end in tickets.items() if end < now]:
            del tickets[t]
        key = secrets.token_hex(16)
        tickets[key] = now + 900
    return key


def clean_photos():
    """Fotos ohne Eintrag nach 7 Tagen entfernen (z. B. abgebrochene Einträge)."""
    used = {p for e in state()["e"] for p in e["photos"]}
    for f in PHOTOS.glob("*.jpg"):
        if f.name not in used and time.time() - f.stat().st_mtime > 7 * 86400:
            f.unlink()


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def login_page(self, msg="", code=200):
        page = (WEB / "login.html").read_text()
        self.reply(code, page.replace("<!--MSG-->", f'<p role="alert">{msg}</p>' if msg else "").encode(), "text/html; charset=utf-8")

    def logged_in(self):
        m = re.search(r"(?:^|;\s*)katzen=([0-9a-f]{64})(?:;|$)", self.headers.get("Cookie", ""))
        return bool(PASSWORD and m and hmac.compare_digest(m[1], TOKEN))

    def login(self):
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            size = 0
        if not 0 < size <= 2000:
            self.close_connection = True
            return self.reply(400)
        pw = parse_qs(self.rfile.read(size).decode("utf-8", "replace")).get("passwort", [""])[0]
        with login_lock:  # einer nach dem anderen, Fehlversuche bremsen
            if not (PASSWORD and hmac.compare_digest(pw.encode(), PASSWORD.encode())):
                time.sleep(1)
                return self.login_page("Das Passwort stimmt nicht.", 401)
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", f"katzen={TOKEN}; Max-Age=31536000; Path=/; HttpOnly; SameSite=Lax")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def reply(self, code, body=b"", ctype="application/json", cache="no-store", extra=None):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def export(self, key, name):
        with lock:
            ok = tickets.get(key, 0) > time.time()
        if not ok:
            return self.reply(403, "Dieser Link ist abgelaufen. Bitte in der App neu exportieren.".encode(), "text/plain; charset=utf-8")
        q = {k: v[0] for k, v in parse_qs(self.path.partition("?")[2]).items()}
        start, end = q.get("von") or "0001-01-01", q.get("bis", "")
        cats = {"0": [0], "1": [1]}.get(q.get("katze"), [0, 1])
        if not is_date(start) or not is_date(end) or start > end:
            return self.reply(400)
        if name == "katzentagebuch.pdf":
            body, ctype, how = make_pdf(state(), start, end, cats, load_photo if q.get("fotos") == "1" else None), "application/pdf", "inline"
        elif name == "katzentagebuch.csv":
            body, ctype, how = make_csv(state(), start, end, cats), "text/csv; charset=utf-8", "attachment"
        else:
            return self.reply(404)
        self.reply(200, body, ctype, extra={"Content-Disposition": f'{how}; filename="{name}"'})

    def handle_all(self):
        path = self.path.split("?")[0].strip("/")
        parts = path.split("/")
        m = self.command
        direct = self.server.server_address[1] == DIRECT
        if not direct and self.client_address[0] not in ALLOWED:
            return self.reply(403)
        if m == "GET" and path == "icon.png":
            return self.reply(200, (WEB / path).read_bytes(), "image/png", "max-age=86400")
        if m == "GET" and path == "manifest.json":
            return self.reply(200, (WEB / path).read_bytes(), "application/manifest+json")
        if direct and m == "POST" and path == "login":
            return self.login()
        # Der Link trägt seinen eigenen Schlüssel, weil iOS ihn außerhalb der App öffnet.
        if m == "GET" and parts[0] == "export" and len(parts) == 3:
            return self.export(parts[1], parts[2])
        if direct and not self.logged_in():
            if m == "GET" and path in ("", "index.html", "login"):
                return self.login_page("" if PASSWORD else "Bitte zuerst in Home Assistant unter Konfiguration ein Passwort festlegen.")
            self.close_connection = True
            return self.reply(401)
        if m == "GET" and path in ("", "index.html"):
            return self.reply(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        if m == "GET" and path == "api/state":
            # Unverändert? Dann reicht die Versionsnummer.
            with lock:
                rev = db.execute("SELECT rev FROM meta").fetchone()[0]
            if self.path.partition("?")[2] == f"rev={rev}":
                return self.reply(200, {"rev": rev})
            return self.reply(200, state())
        if m == "GET" and parts[:2] == ["api", "photos"] and len(parts) == 3 and PHOTO.fullmatch(parts[2]):
            f = PHOTOS / parts[2]
            if f.is_file():
                return self.reply(200, f.read_bytes(), "image/jpeg", "private, max-age=31536000, immutable")
            return self.reply(404)
        if m in ("PUT", "POST"):
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self.reply(400)
            if not 0 < size <= (MAX_PHOTO if path == "api/photos" else MAX_JSON):
                self.close_connection = True
                return self.reply(400)
            body = self.rfile.read(size)
        if m == "POST" and path == "api/export":
            return self.reply(200, {"key": new_ticket()})
        if m == "POST" and path == "api/import":
            try:
                pw = json.loads(body)["passwort"]
            except (ValueError, KeyError, TypeError):
                return self.reply(400)
            return self.reply(*import_old(pw)) if text(pw, 500) else self.reply(400)
        if m == "POST" and path == "api/photos":
            if len(body) != size or not body.startswith(b"\xff\xd8\xff"):
                return self.reply(400)
            name = uuid.uuid4().hex + ".jpg"
            (PHOTOS / name).write_bytes(body)
            return self.reply(200, {"id": name})
        if len(parts) == 3 and parts[0] == "api" and parts[1] in ("e", "f", "t", "g", "d", "names") and ID.fullmatch(parts[2]):
            _, kind, id_ = parts
            if m == "DELETE" and kind != "names":
                write(kind, id_, None)
                return self.reply(200, {})
            if m == "PUT" and (kind != "names" or id_ == "names"):
                try:
                    v = json.loads(body)
                except ValueError:
                    return self.reply(400)
                if not valid(kind, id_, v):
                    return self.reply(400)
                write(kind, id_, v)
                return self.reply(200, {})
        self.reply(404)

    do_GET = do_PUT = do_POST = do_DELETE = handle_all

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    clean_photos()
    print("Web-App: Port 8098" + ("" if PASSWORD else " (gesperrt, bis ein Passwort festgelegt ist)"))
    threading.Thread(target=ThreadingHTTPServer(("0.0.0.0", DIRECT), Handler).serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
