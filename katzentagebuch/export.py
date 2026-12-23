"""Export als PDF (für den Tierarzt) und als CSV-Tabelle, ohne Zusatzpakete."""
import csv, io, zlib
from datetime import date, timedelta

LEVELS = ["", "leicht", "mittel", "stark"]
# Zeichenbreiten von Helvetica und Helvetica-Bold ab Zeichen 32 (WinAnsi)
WIDTHS = {
    "F1": [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 761, 556, 556, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 556, 611, 556, 556, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 556, 500, 667, 278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611, 667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278, 556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500],
    "F2": [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 761, 556, 611, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 611, 611, 611, 611, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 611, 500, 667, 278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 611, 556, 278, 333, 333, 365, 556, 834, 834, 834, 611, 722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278, 611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556],
}


def de(s):
    y, m, d = s.split("-")
    return f"{int(d)}.{int(m)}.{y}"


def pick(state, start, end, cats):
    """Einträge im Zeitraum, sortiert, und die passenden Futterumstellungen."""
    e = sorted((x for x in state["e"] if start <= x["date"] <= end and x["cat"] in cats), key=lambda x: (x["date"], x["cat"]))
    f = sorted((x for x in state["f"] if x["start"] <= end and (x["end"] or end) >= start and (x["cat"] == 2 or x["cat"] in cats)), key=lambda x: x["start"])
    return e, f


def make_csv(state, start, end, cats):
    entries, foods = pick(state, start, end, cats)
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    # Text, der wie eine Formel beginnt, soll Excel nicht ausführen.
    safe = lambda s: "'" + s if s[:1] in ("=", "+", "-", "@") else s
    w.writerow(["Datum", "Katze", "Auffälligkeit", "Stärke", "Kommentar", "Futterumstellung", "Fotos"])
    for x in entries:
        food = ", ".join(f["name"] for f in foods if f["cat"] in (2, x["cat"]) and f["start"] <= x["date"] <= (f["end"] or x["date"]))
        for name, level in (x["sy"] or {("Notiz" if x["note"] or x["photos"] else "alles normal"): 0}).items():
            w.writerow([de(x["date"]), safe(state["names"][x["cat"]]), safe(name), LEVELS[level], safe(x["note"]), safe(food), len(x["photos"])])
    return ("\ufeff" + out.getvalue()).encode()


def jpeg_size(b):
    i = 2
    while i + 9 < len(b) and b[i] == 0xFF:
        if b[i + 1] in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big"), b[i + 9]
        i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    return None


class Pdf:
    WIDTH, HEIGHT, MARGIN = 595, 842, 50

    def __init__(self):
        self.pages, self.images = [], []
        self.new_page()

    def new_page(self):
        self.ops, self.used = [], []
        self.pages.append((self.ops, self.used))
        self.y = self.HEIGHT - self.MARGIN

    def need(self, h):
        if self.y - h < self.MARGIN:
            self.new_page()

    @staticmethod
    def width(s, font, size):
        return sum(WIDTHS[font][c - 32] for c in s.encode("cp1252", "replace") if c >= 32) * size / 1000

    def text(self, s, size=10.5, font="F1", color="0.06 0.16 0.18", indent=0, after=3):
        room = self.WIDTH - 2 * self.MARGIN - indent
        s = s.encode("cp1252", "ignore").decode("cp1252")  # Emojis kann die PDF-Schrift nicht darstellen
        for para in s.replace("\r", "").replace("\t", " ").split("\n"):
            line, lines = "", []
            for word in para.split(" "):
                while self.width(word, font, size) > room:  # überlange Wörter teilen
                    n = len(word)
                    while self.width(word[:n], font, size) > room:
                        n -= 1
                    if line:
                        lines.append(line)
                        line = ""
                    lines.append(word[:n])
                    word = word[n:]
                if line and self.width(line + " " + word, font, size) > room:
                    lines.append(line)
                    line = word
                else:
                    line = f"{line} {word}" if line else word
            for ln in lines + [line]:
                self.need(size * 1.35)
                self.y -= size * 1.35
                raw = ln.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
                self.ops.append(f"BT /{font} {size} Tf {color} rg {self.MARGIN + indent} {self.y:.1f} Td (".encode() + raw + b") Tj ET")
        self.y -= after

    def rule(self):
        self.y -= 4
        self.ops.append(f"0.8 0.85 0.86 RG 0.7 w {self.MARGIN} {self.y:.1f} m {self.WIDTH - self.MARGIN} {self.y:.1f} l S".encode())
        self.y -= 4

    def photos(self, files, indent=0):
        x = self.MARGIN + indent
        row = 150
        placed = False
        for data in files:
            size = jpeg_size(data)
            if not size or size[2] not in (1, 3):
                continue
            w, h, _ = size
            k = min(230 / w, row / h)
            if not placed or x + w * k > self.WIDTH - self.MARGIN:
                self.need(row + 10)
                self.y -= row + 6
                x = self.MARGIN + indent
                placed = True
            self.images.append((data, size))
            n = len(self.images)
            self.used.append(n)
            self.ops.append(f"q {w * k:.1f} 0 0 {h * k:.1f} {x:.1f} {self.y + row - h * k:.1f} cm /I{n} Do Q".encode())
            x += w * k + 8
        if placed:
            self.y -= 6

    def build(self):
        objs = [b"<< /Type /Catalog /Pages 2 0 R /Lang (de) >>", None]
        for name in ("Helvetica", "Helvetica-Bold"):
            objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode())
        ids = {}
        for n, (data, (w, h, c)) in enumerate(self.images, 1):
            space = "DeviceRGB" if c == 3 else "DeviceGray"
            objs.append(f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /{space} /BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream")
            ids[n] = len(objs)
        kids = []
        for i, (ops, used) in enumerate(self.pages, 1):
            foot = f"BT /F1 9 Tf 0.35 0.45 0.47 rg {self.MARGIN} 28 Td (Seite {i} von {len(self.pages)}) Tj ET".encode()
            body = zlib.compress(b"\n".join(ops + [foot]))
            objs.append(f"<< /Length {len(body)} /Filter /FlateDecode >>\nstream\n".encode() + body + b"\nendstream")
            xo = " ".join(f"/I{n} {ids[n]} 0 R" for n in used)
            objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.WIDTH} {self.HEIGHT}] /Contents {len(objs)} 0 R /Resources << /Font << /F1 3 0 R /F2 4 0 R >> /XObject << {xo} >> >> >>".encode())
            kids.append(f"{len(objs)} 0 R")
        objs[1] = f"<< /Type /Pages /Count {len(kids)} /Kids [{' '.join(kids)}] >>".encode()
        out, pos = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for i, o in enumerate(objs, 1):
            pos.append(len(out))
            out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
        start = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{p:010d} 00000 n \n".encode() for p in pos)
        out += f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()
        return bytes(out)


def days(n):
    return f"{n} Tag" if n == 1 else f"{n} Tage"


def make_pdf(state, start, end, cats, load_photo):
    entries, foods = pick(state, start, end, cats)
    if entries and start < entries[0]["date"]:
        shown = entries[0]["date"] if start == "0001-01-01" else start
    else:
        shown = start if start != "0001-01-01" else end
    p = Pdf()
    p.text("Katzentagebuch", 24, "F2", after=2)
    p.text(f"{de(shown)} bis {de(end)}", 12, color="0.3 0.4 0.42", after=8)
    for c in cats:
        mine = [x for x in entries if x["cat"] == c]
        noted = {x["date"] for x in mine}
        bad = {x["date"] for x in mine if x["sy"]}
        p.need(120)
        p.rule()
        p.text(state["names"][c], 17, "F2", after=2)
        p.text(f"{days(len(noted))} notiert, davon {len(bad)} mit Auffälligkeiten.", after=6)
        names = {}
        for x in mine:
            for s, l in x["sy"].items():
                d = names.setdefault(s, {})
                d[x["date"]] = max(l, d.get(x["date"], 0))
        for s, d in sorted(names.items(), key=lambda i: -len(i[1])):
            n = [sum(v == l for v in d.values()) for l in (1, 2, 3)]
            p.text(f"{s}: {days(len(d))} (" + ", ".join(f"{k}x {LEVELS[i + 1]}" for i, k in enumerate(n) if k) + ")", indent=10, after=1)
        own = [f for f in foods if f["cat"] in (2, c)]
        if own:
            p.y -= 6
            p.text("Futterumstellungen", 12, "F2", after=2)
            for f in own:
                p.text(f"{f['name']}: {de(f['start'])} bis {de(f['end']) if f['end'] else 'heute, läuft noch'}", indent=10, after=1)
        tasks = [t for t in state.get("t", []) if t["cat"] in (2, c)]
        done = [(t, sorted(d["on"] for d in state["d"] if d["t"] == t["id"] and start <= d["on"] <= end)) for t in tasks]
        done = [i for i in done if i[1]]
        if done:
            p.y -= 6
            p.text("Erledigte Aufgaben", 12, "F2", after=2)
            for t, on in done:
                p.text(f"{t['name']}: {len(on)}-mal, zuletzt am {de(on[-1])}" + (f" ({t['note']})" if t["note"] else ""), indent=10, after=1)
        log = [x for x in mine if x["sy"] or x["note"] or x["photos"]]
        if log:
            p.y -= 6
            p.text("Einträge", 12, "F2", after=4)
        for x in log:
            p.need(48)
            p.text(de(x["date"]) + ("  " + ", ".join(f"{s} ({LEVELS[l]})" for s, l in x["sy"].items()) if x["sy"] else ""), 10.5, "F2", indent=10, after=1)
            if x["note"]:
                p.text(x["note"], indent=10, after=2)
            if load_photo:
                p.photos([b for b in map(load_photo, x["photos"]) if b], indent=10)
            p.y -= 4
        p.y -= 8
    p.text("Eigene Beobachtungen aus dem Haushalt, keine Diagnose.", 9, color="0.35 0.45 0.47")
    return p.build()
