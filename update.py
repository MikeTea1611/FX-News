#!/usr/bin/env python3
"""FX News – tự cập nhật miễn phí, không dùng AI.

Chạy bởi GitHub Actions mỗi giờ. Chỉ dùng thư viện chuẩn của Python.
Nguồn:
  - Forex Factory (feed JSON công khai): lịch tin tuần này, dự báo, kỳ trước.
  - FRED (Fed St. Louis, CSV công khai): số thực tế, lợi suất, giá dầu, Nasdaq 100, S&P 500, lãi suất Fed.
  - schedule.json: lịch chính thức các tháng tới (sửa tay khi có lịch mới).
  - Google News RSS: tiêu đề tin, chấm tác động bằng từ khóa.
Ghi kết quả vào docs/data.json để trang web đọc.
"""
import csv, io, json, os, re, sys, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone, date

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "docs", "data.json")
VN = timezone(timedelta(hours=7))
UA = {"User-Agent": "Mozilla/5.0 (fx-news; personal use)"}

# ---------- tải dữ liệu ----------
import socket, threading, time
socket.setdefaulttimeout(15)

def get(url, timeout=15, deadline=25):
    """Tải URL với giới hạn cứng `deadline` giây, kể cả khi server trả rất chậm."""
    box = {}
    def run():
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                box["v"] = r.read().decode("utf-8", "replace")
        except Exception as e:
            box["e"] = e
    t0 = time.time()
    th = threading.Thread(target=run, daemon=True); th.start(); th.join(deadline)
    host = url.split("/")[2]
    if th.is_alive():
        print(f"  chậm quá {deadline}s, bỏ qua: {host}", flush=True)
        raise TimeoutError(f"{host} quá {deadline}s")
    if "e" in box:
        print(f"  lỗi {host}: {box['e']}", flush=True)
        raise box["e"]
    print(f"  ok {host} {time.time()-t0:.1f}s", flush=True)
    return box["v"]

FRED_KEY = os.environ.get("FRED_KEY", "").strip()

def fred(series):
    """Trả về danh sách (date, value) đã bỏ ô trống.
    Có FRED_KEY (GitHub Secret) thì dùng API chính thức api.stlouisfed.org, không thì tải CSV."""
    if FRED_KEY:
        start = (date.today() - timedelta(days=900)).isoformat()
        js = json.loads(get(f"https://api.stlouisfed.org/fred/series/observations?series_id={series}"
                            f"&api_key={FRED_KEY}&file_type=json&observation_start={start}"))
        out = []
        for o in js.get("observations", []):
            try: out.append((date.fromisoformat(o["date"]), float(o["value"])))
            except (ValueError, KeyError): pass
        return out
    txt = get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}")
    rows = list(csv.reader(io.StringIO(txt)))
    out = []
    for r in rows[1:]:
        if len(r) < 2 or r[1] in ("", "."):
            continue
        try:
            out.append((date.fromisoformat(r[0]), float(r[1])))
        except ValueError:
            pass
    return out

def yahoo(sym):
    """Giá đóng cửa ngày từ Yahoo Finance (2 năm)."""
    js = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=2y&interval=1d"))
    r = js["chart"]["result"][0]
    out = []
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c is not None:
            out.append((datetime.fromtimestamp(t, timezone.utc).date(), float(c)))
    return out

def yahoo_1h(sym):
    """Nến 1 giờ 60 ngày gần nhất (UTC): [(datetime, high, low, close)]."""
    js = json.loads(get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=60d&interval=60m"))
    r = js["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    return [(datetime.fromtimestamp(t, timezone.utc), float(h), float(l), float(c))
            for t, h, l, c in zip(r["timestamp"], q["high"], q["low"], q["close"]) if None not in (h, l, c)]

STRONG = {"CPI_CORE_MM", "NFP", "FED", "SPECIAL", "PCE_CORE"}

def move48(bars, t_utc):
    """Kiểm định tin: giá đi xa nhất lên/xuống và ròng (%) trong 48 giờ sau tin."""
    before = [b for b in bars if b[0] <= t_utc - timedelta(hours=1)]
    after = [b for b in bars if t_utc - timedelta(hours=1) < b[0] <= t_utc + timedelta(hours=47)]
    if not before or len(after) < 30:
        return None   # chưa đủ 48 giờ
    p0 = before[-1][3]
    return {"up": round(pct(max(b[1] for b in after), p0), 2), "dn": round(pct(min(b[2] for b in after), p0), 2),
            "net": round(pct(after[-1][3], p0), 2)}

def stooq(sym):
    txt = get(f"https://stooq.com/q/d/l/?s={sym}&i=d")
    out = []
    for r in list(csv.reader(io.StringIO(txt)))[1:]:
        try: out.append((date.fromisoformat(r[0]), float(r[4])))
        except (ValueError, IndexError): pass
    return out[-600:]

def first_ok(log, *tries):
    for fn, arg in tries:
        v = safe(fn, arg, log=log)
        if v and len(v) > 30:
            return v
    return []

def safe(fn, *a, default=None, log=None):
    try:
        return fn(*a)
    except Exception as e:  # nguồn lỗi thì giữ dữ liệu cũ
        if log is not None:
            msg = f"{fn.__name__}{a}: {e}"
            k = os.environ.get("FRED_KEY", "")
            log.append(msg.replace(k, "***") if k else msg)   # không để lộ key trong data.json
        return default

# ---------- luật chấm điểm bối cảnh (giống sheet) ----------
def clamp(x, lo=-2, hi=2):
    return max(lo, min(hi, x))

def ema(vals, n):
    k = 2 / (n + 1); e = vals[0]; out = []
    for v in vals:
        e = v * k + e * (1 - k); out.append(e)
    return out

def pct(a, b):
    return (a / b - 1) * 100

def ctx_fed(s):
    if not s:
        return None
    today = s[-1][0]; recent = [(d, v) for d, v in s if d >= today - timedelta(days=180)]
    ups = downs = 0
    for (d0, v0), (d1, v1) in zip(recent, recent[1:]):
        if v1 > v0: ups += 1
        if v1 < v0: downs += 1
    lvl = s[-1][1]
    if ups and not downs:
        sc = -2 if ups >= 2 else -1; st = f"Đã tăng lãi {ups} lần trong 6 tháng, trần {lvl:.2f}%"
    elif downs and not ups:
        sc = 2 if downs >= 2 else 1; st = f"Đã cắt lãi {downs} lần trong 6 tháng, trần {lvl:.2f}%"
    else:
        sc = 0; st = f"Không đổi lãi suất 6 tháng qua, trần {lvl:.2f}%"
    return {"key": "fed", "score": sc, "status": st, "why": "Theo số lần tăng/cắt 6 tháng gần nhất (không tính kỳ vọng thị trường)"}

def ctx_yields(s):
    if len(s) < 25:
        return None
    lvl = s[-1][1]; chg = lvl - s[-22][1]
    if lvl > 5.2 or chg > 0.3: sc = -2
    elif lvl >= 4.8: sc = -1
    elif lvl >= 4.4: sc = 0
    elif lvl >= 4.0 or chg < -0.3: sc = 1
    else: sc = 2
    if chg < -0.3 and sc < 1: sc = 1
    return {"key": "yields", "score": sc, "status": f"10 năm {lvl:.2f}%, 1 tháng {chg:+.2f} điểm %", "why": "Ngưỡng 4.0 / 4.4 / 4.8 / 5.2%"}

def ctx_infl(core, head):
    if len(core) < 16 or len(head) < 16:
        return None
    mm = [pct(core[i][1], core[i - 1][1]) for i in range(len(core) - 3, len(core))]
    yy_now = pct(head[-1][1], head[-13][1]); yy_3 = pct(head[-4][1], head[-16][1])
    last = round(mm[-1], 1)
    if last >= 0.4: sc = -2
    elif last >= 0.3 or yy_now > yy_3 + 0.1: sc = -1
    elif last <= 0.1 and yy_now < yy_3: sc = 2
    elif last <= 0.2 and round(mm[-2], 1) <= 0.2 and yy_now < yy_3: sc = 1
    else: sc = 0
    return {"key": "inflation", "score": sc, "status": f"CPI lõi m/m {last:.1f}%, CPI y/y {yy_now:.1f}% (3 tháng trước {yy_3:.1f}%)",
            "why": f"Số tháng {core[-1][0]:%m/%Y}"}

def ctx_trend(nd):
    if len(nd) < 260:
        return None, None
    c = [v for _, v in nd]; e = ema(c, 200)
    dev = pct(c[-1], e[-1]); slope = e[-1] - e[-11]
    if dev < -5 and slope < 0: sc = -2
    elif dev < 0 and slope < 0: sc = -1
    elif dev > 5 and c[-1] >= max(c[-260:]) * 0.99: sc = 2
    elif dev > 0 and slope > 0: sc = 1
    else: sc = 0
    return ({"key": "trend", "score": sc, "status": f"Nasdaq 100 lệch EMA200 ngày {dev:+.1f}%, EMA {'dốc lên' if slope > 0 else 'dốc xuống'}",
             "why": f"Giá đóng cửa {nd[-1][0]:%d/%m}"}, {"dev": round(dev, 2), "slope": round(slope, 1), "asof": nd[-1][0].isoformat()})

def ctx_ai(nd, sp):
    if len(nd) < 25 or len(sp) < 25:
        return None
    spm = dict(sp); common = [d for d, _ in nd if d in spm]
    if len(common) < 22:
        return None
    ndm = dict(nd); d1, d0 = common[-1], common[-22]
    rel = pct(ndm[d1], ndm[d0]) - pct(spm[d1], spm[d0])
    sc = -2 if rel < -4 else -1 if rel < -1.5 else 2 if rel > 4 else 1 if rel > 1.5 else 0
    return {"key": "ai", "score": sc, "status": f"Nasdaq 100 so với S&P 500 trong 1 tháng: {rel:+.1f} điểm %",
            "why": "Đo sức mạnh nhóm công nghệ/AI bằng chênh lệch hiệu suất"}

def ctx_other(oil):
    if len(oil) < 25:
        return None
    ch = pct(oil[-1][1], oil[-22][1])
    sc = -2 if ch > 15 else -1 if ch > 7 else 2 if ch < -15 else 1 if ch < -7 else 0
    return {"key": "other", "score": sc, "status": f"Dầu WTI {oil[-1][1]:.1f} USD, 1 tháng {ch:+.1f}%",
            "why": "Dầu tăng mạnh đẩy lạm phát, Fed khó nới lỏng, bất lợi cho NAS"}

def ctx_usd(s):
    if len(s) < 25:
        return None
    ch = pct(s[-1][1], s[-22][1]) if s[-1][0] - s[-22][0] < timedelta(days=40) else pct(s[-1][1], s[-5][1])
    sc = -2 if ch > 2 else -1 if ch > 0.75 else 2 if ch < -2 else 1 if ch < -0.75 else 0
    return {"key": "usd", "score": sc, "status": f"Chỉ số USD {s[-1][1]:.2f}, 1 tháng {ch:+.1f}% (số ngày {s[-1][0]:%d/%m})",
            "why": "USD mạnh lên là bất lợi cho vàng"}

def ctx_gold_trend(g):
    if len(g) < 260:
        return None, None
    c = [v for _, v in g]; e = ema(c, 200)
    dev = pct(c[-1], e[-1]); slope = e[-1] - e[-11]
    if dev < -5 and slope < 0: sc = -2
    elif dev < 0 and slope < 0: sc = -1
    elif dev > 5 and c[-1] >= max(c[-260:]) * 0.99: sc = 2
    elif dev > 0 and slope > 0: sc = 1
    else: sc = 0
    return ({"key": "trend", "score": sc, "status": f"Vàng {c[-1]:,.0f} USD, lệch EMA200 ngày {dev:+.1f}%, EMA {'dốc lên' if slope > 0 else 'dốc xuống'}",
             "why": f"Giá đóng cửa {g[-1][0]:%d/%m}"}, {"dev": round(dev, 2), "slope": round(slope, 1), "asof": g[-1][0].isoformat()})

def ctx_gold_risk(oil, fedc):
    """Tương quan dầu - vàng đổi chiều theo Fed:
    Fed thắt chặt: dầu tăng -> lạm phát -> lãi suất cao hơn -> bất lợi cho vàng (như 2026).
    Fed nới lỏng: dầu tăng/chiến sự -> tin trú ẩn -> có lợi cho vàng (như 2025)."""
    c = ctx_other(oil)
    if not c:
        return None
    f = (fedc or {}).get("score", 0) or 0
    if f < 0:
        return {**c, "why": "Chế độ Fed THẮT CHẶT: dầu tăng làm lạm phát và lãi suất tăng, bất lợi cho vàng"}
    if f > 0:
        return {**c, "score": -c["score"], "why": "Chế độ Fed NỚI LỎNG: dầu tăng, chiến sự là tin trú ẩn, có lợi cho vàng"}
    return {**c, "score": 0, "why": "Fed đứng yên 6 tháng: chiều tác động của dầu lên vàng chưa rõ, không chấm"}

# ---------- tin kinh tế ----------
# key: (từ khóa tiêu đề Forex Factory, tên tiếng Việt)
FF_MAP = [
    ("CPI_CORE_MM", r"^Core CPI m/m", "CPI lõi m/m (%)"),
    ("CPI_YY", r"^CPI y/y", "CPI tổng y/y (%)"),
    ("NFP", r"^Non-Farm Employment Change", "NFP (nghìn việc làm)"),
    ("UNEMP", r"^Unemployment Rate", "Tỷ lệ thất nghiệp (%)"),
    ("PPI", r"^PPI m/m", "PPI m/m (%)"),
    ("RETAIL", r"^Retail Sales m/m", "Bán lẻ m/m (%)"),
    ("JOLTS", r"^JOLTS", "JOLTS (triệu việc làm trống)"),
    ("ISM_M", r"^ISM Manufacturing PMI", "ISM sản xuất"),
    ("ISM_S", r"^ISM Services PMI", "ISM dịch vụ"),
    ("GDP", r"GDP q/q", "GDP (% năm hóa)"),
    ("PCE_CORE", r"^Core PCE Price Index m/m", "PCE lõi m/m (%)"),
    ("ECI", r"^Employment Cost Index", "ECI – chi phí lao động (%)"),
    ("CLAIMS", r"^Unemployment Claims", "Đơn trợ cấp thất nghiệp (nghìn)"),
    ("FED", r"^Federal Funds Rate", "Fed quyết định lãi suất (bp)"),
    ("FED_TONE", r"^FOMC Press Conference", "Họp báo Fed"),
]
STRONG = {"CPI_CORE_MM", "NFP", "FED", "FED_TONE", "PCE_CORE", "EARNINGS"}

def ffnum(s):
    if not s:
        return None
    m = re.search(r"-?\d+(\.\d+)?", s.replace(",", ""))
    return float(m.group()) if m else None

def parse_ff(js):
    out = []
    for e in js:
        if e.get("country") != "USD" or e.get("impact") != "High":
            continue
        key, name = "OTHER", e.get("title", "")
        for k, rx, vn in FF_MAP:
            if re.search(rx, e.get("title", "")):
                key, name = k, vn; break
        dt = datetime.fromisoformat(e["date"]).astimezone(VN)
        f, p = ffnum(e.get("forecast")), ffnum(e.get("previous"))
        if key == "FED" and f is not None and p is not None:
            f, p = round((f - p) * 100), None   # đổi sang số bp thay đổi
        out.append({"date": dt.strftime("%Y-%m-%d"), "time": dt.strftime("%H:%M"), "key": key, "name": name,
                    "previous": p, "forecast": f, "actual": None, "manual": None, "note": "", "src": "ff"})
    return out

def ref_period(key, rel):
    """Kỳ dữ liệu mà một lần công bố ở ngày rel sẽ có trên FRED."""
    if key in ("CPI_CORE_MM", "CPI_YY", "NFP", "UNEMP", "PPI", "RETAIL", "PCE_CORE"):
        m = rel.replace(day=1) - timedelta(days=1); return m.replace(day=1)
    if key == "JOLTS":
        m = (rel.replace(day=1) - timedelta(days=1)).replace(day=1) - timedelta(days=1); return m.replace(day=1)
    if key in ("GDP", "ECI"):
        q = (rel.month - 1) // 3; y = rel.year
        if q == 0: return date(y - 1, 10, 1)
        return date(y, 3 * (q - 1) + 1, 1)
    if key == "CLAIMS":
        return rel - timedelta(days=(rel.weekday() - 5) % 7 or 7)  # thứ Bảy tuần trước
    return None

def actual_from_fred(key, rel, F):
    per = ref_period(key, rel)
    def at(series, d):
        s = F.get(series) or []
        for i in range(len(s) - 1, -1, -1):
            if s[i][0] == d:
                return i, s
        return None, s
    def mm(series):
        i, s = at(series, per)
        return None if i is None or i < 1 else round(pct(s[i][1], s[i - 1][1]), 1)
    if key == "CPI_CORE_MM": return mm("CPILFESL")
    if key == "PPI": return mm("PPIFIS")
    if key == "RETAIL": return mm("RSAFS")
    if key == "PCE_CORE": return mm("PCEPILFE")
    if key == "CPI_YY":
        i, s = at("CPIAUCSL", per); return None if i is None or i < 12 else round(pct(s[i][1], s[i - 12][1]), 1)
    if key == "NFP":
        i, s = at("PAYEMS", per); return None if i is None or i < 1 else round(s[i][1] - s[i - 1][1])
    if key == "UNEMP":
        i, s = at("UNRATE", per); return None if i is None else s[i][1]
    if key == "JOLTS":
        i, s = at("JTSJOL", per); return None if i is None else round(s[i][1] / 1000, 2)
    if key == "GDP":
        i, s = at("A191RL1Q225SBEA", per); return None if i is None else s[i][1]
    if key == "ECI":
        i, s = at("ECIALLCIV", per); return None if i is None or i < 1 else round(pct(s[i][1], s[i - 1][1]), 1)
    if key == "CLAIMS":
        i, s = at("ICSA", per); return None if i is None else round(s[i][1] / 1000)
    if key == "FED":
        s = F.get("DFEDTARU") or []
        before = [v for d, v in s if d < rel]; after = [v for d, v in s if d >= rel + timedelta(days=1)]
        return None if not before or not after else round((after[0] - before[-1]) * 100)
    return None

# ---------- tin tức (từ khóa) ----------
NEG = ["fall", "falls", "drop", "drops", "slide", "slump", "plunge", "tumble", "sell-off", "selloff", "rout", "sink", "worst", "fear", "hawkish", "hike"]
POS = ["rise", "rises", "gain", "gains", "rally", "surge", "jump", "record", "rebound", "climb", "beat", "dovish", "cut"]

def news(q="Nasdaq+stocks"):
    xml = get(f"https://news.google.com/rss/search?q={q}+when:2d&hl=en-US&gl=US&ceid=US:en")
    root = ET.fromstring(xml); items = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip(); link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate") or ""
        try:
            dt = datetime.strptime(pub[:25], "%a, %d %b %Y %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(VN)
            when = dt.strftime("%d/%m %H:%M"); ts = dt.timestamp()
        except ValueError:
            when, ts = "", 0
        low = " " + t.lower() + " "
        sc = sum(w in low for w in POS) - sum(w in low for w in NEG)
        items.append({"timeVN": when, "ts": ts, "title": t, "impact": (sc > 0) - (sc < 0),
                      "why": "Chấm tự động theo từ khóa", "url": link if link.startswith("https://") else ""})
    items.sort(key=lambda x: -x["ts"])
    seen, out = set(), []
    for x in items:
        k = x["title"][:60]
        if k in seen: continue
        seen.add(k); out.append(x)
        if len(out) >= 8: break
    return out

# ---------- chạy ----------
def zone_sync(ffev, span, specials):
    """Giữ lịch của indicator NEWS ZONE (zone_schedule.json) khớp với Forex Factory.
    - Tin Fed/CPI/NFP trên FF lệch giờ/ngày so với lịch cũ (trong vòng 20 ngày) -> tự dời.
    - Tin mới chưa có (vd lịch năm sau) -> tự thêm.
    - Tin trong lịch mà FF không còn (bị hoãn) -> đếm, vắng 6 lần cập nhật liên tiếp thì bỏ.
    - Sự kiện đặc biệt trong special.json -> tự thêm.
    Có thay đổi thì tạo lại docs/NEWS_ZONE.pine."""
    path = os.path.join(ROOT, "zone_schedule.json")
    try:
        Z = json.load(open(path, encoding="utf-8"))
    except Exception as ex:
        print("zone_schedule.json lỗi:", ex, flush=True); return None
    ev, miss, changes = Z["events"], Z.setdefault("miss", {}), Z.setdefault("changes", [])
    NAME = {"CPI": "CPI", "FED": "Fed quyết định lãi suất", "NFP": "NFP", "SPECIAL": "Sự kiện đặc biệt"}
    MAPK = {"CPI_CORE_MM": "CPI", "CPI_YY": "CPI", "NFP": "NFP", "FED": "FED"}
    U = lambda e: datetime.fromisoformat(e["utc"]).replace(tzinfo=timezone.utc)
    iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    vn = lambda t: t.astimezone(VN).strftime("%H:%M %d/%m/%Y")
    near1h = lambda a, b: abs((a - b).total_seconds()) <= 3600
    now = datetime.now(VN); log_ = []
    pending = []
    if ffev and span:
        ff = set()
        for e in ffev:
            if e["key"] in MAPK and re.match(r"^\d\d:\d\d$", e.get("time") or ""):
                ff.add((MAPK[e["key"]], datetime.fromisoformat(f'{e["date"]}T{e["time"]}').replace(tzinfo=VN).astimezone(timezone.utc)))
        matched = set()
        for k, t in ff:
            for n, e in enumerate(ev):
                if e["k"] == k and near1h(U(e), t): matched.add(n)
        for k, t in sorted(ff, key=lambda x: x[1]):
            if any(e["k"] == k and near1h(U(e), t) for e in ev):
                continue
            cand = [n for n, e in enumerate(ev) if e["k"] == k and n not in matched and abs((U(e) - t).days) <= 20]
            if cand:
                n = min(cand, key=lambda n: abs(U(ev[n]) - t))
                log_.append(f"{NAME[k]}: dời từ {vn(U(ev[n]))} sang {vn(t)}")
                ev[n]["utc"] = iso(t); matched.add(n)
            else:
                ev.append({"utc": iso(t), "k": k}); matched.add(len(ev) - 1)
                log_.append(f"{NAME[k]}: thêm tin mới {vn(t)}")
        lo, hi = span
        keep = []
        for n, e in enumerate(ev):
            t = U(e)
            if e["k"] != "SPECIAL" and lo <= t <= hi and n not in matched and t > datetime.now(timezone.utc):
                c = miss.get(e["utc"], 0) + 1
                if c >= 6:
                    log_.append(f"{NAME[e['k']]}: bỏ tin {vn(t)} (không còn trên lịch Forex Factory, có thể bị hoãn)")
                    miss.pop(e["utc"], None); continue
                miss[e["utc"]] = c
                pending.append({"kind": NAME[e["k"]], "msg": f"Tin {vn(t)} không thấy trên lịch Forex Factory ({c}/6 lần kiểm tra). Nếu vẫn vắng sẽ tự bỏ khỏi indicator."})
            else:
                miss.pop(e["utc"], None)
            keep.append(e)
        ev[:] = keep
    for sp in specials or []:
        try:
            t = datetime.fromisoformat(f'{sp["date"]}T{sp.get("time") or "00:00"}').replace(tzinfo=VN)
        except Exception:
            continue
        if t > now and not any(e["k"] == "SPECIAL" and abs((U(e) - t).total_seconds()) <= 3 * 3600 for e in ev):
            ev.append({"utc": iso(t), "k": "SPECIAL"}); log_.append(f"Sự kiện đặc biệt: thêm {sp['name']} {vn(t)}")
    if log_:
        ev.sort(key=lambda e: e["utc"])
        Z["version"] = now.strftime("%Y-%m-%d %H:%M")
        changes += [{"at": now.strftime("%d/%m/%Y %H:%M"), "version": Z["version"], "msg": m} for m in log_]
        Z["changes"] = changes[-30:]
        try:
            import build_pine; build_pine_ok = True
        except Exception as ex:
            build_pine_ok = False; print("build_pine lỗi:", ex, flush=True)
        json.dump(Z, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        if build_pine_ok: build_pine.build()
        for m in log_: print("  NEWS ZONE:", m, flush=True)
    else:
        json.dump(Z, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    return {"version": Z["version"], "changes": Z["changes"][-10:], "pending": pending}

ARCH = os.path.join(ROOT, "docs", "news_archive.json")
ARCH_KEYS = {"CPI_CORE_MM", "CPI_YY", "NFP", "UNEMP", "PPI", "RETAIL", "JOLTS", "ISM_M", "ISM_S", "GDP", "PCE_CORE", "ECI", "FED"}

def archive_events(ev, log):
    """Lưu vĩnh viễn dự báo / thực tế / độ lệch / giá chạy 48h của từng tin (không bao giờ xóa),
    để sau này kiểm định trọng số độ lệch so với dự báo. Dự báo chỉ có trên Forex Factory trong tuần hiện tại,
    nên phải chép lại ngay lúc còn thấy."""
    try:
        A = json.load(open(ARCH, encoding="utf-8"))
    except Exception:
        A = {}
    n0 = len(A)
    for e in ev.values():
        if e.get("key") not in ARCH_KEYS or not e.get("date"):
            continue
        k = f'{e["date"]}T{e.get("time") or ""}|{e["key"]}'
        r = A.setdefault(k, {"date": e["date"], "time": e.get("time"), "key": e["key"], "name": e.get("name")})
        for f in ("previous", "forecast", "actual"):
            v = e.get(f)
            if v is not None and v != "":
                r[f] = v
        if r.get("forecast") is not None and r.get("actual") is not None:
            try: r["surprise"] = round(float(r["actual"]) - float(r["forecast"]), 4)
            except Exception: pass
        if e.get("move", {}).get("done"):
            r["move"] = e["move"]
    try:
        json.dump(dict(sorted(A.items())), open(ARCH, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception as ex:
        log.append(f"news_archive: {ex}")
    if len(A) != n0: print(f"news_archive: {n0} -> {len(A)} tin", flush=True)

def main():
    log = []
    old = {}
    if os.path.exists(OUT):
        try: old = json.load(open(OUT, encoding="utf-8"))
        except Exception: old = {}
    sched = json.load(open(os.path.join(ROOT, "schedule.json"), encoding="utf-8"))
    # sự kiện đặc biệt mày tự thêm (bầu cử, chiến tranh, Jackson Hole...) trong special.json
    try:
        for e in json.load(open(os.path.join(ROOT, "special.json"), encoding="utf-8")):
            if e.get("date") and e.get("name"):
                sched.append({"date": e["date"], "time": e.get("time", ""), "key": "SPECIAL",
                              "name": "⚡ " + e["name"], "note": e.get("note", "Sự kiện đặc biệt")})
    except Exception as ex:
        print("special.json lỗi:", ex, flush=True)

    F = {}
    names = ["DFEDTARU", "DGS10", "CPILFESL", "CPIAUCSL", "PAYEMS", "UNRATE", "PPIFIS", "RSAFS", "JTSJOL",
             "A191RL1Q225SBEA", "PCEPILFE", "ECIALLCIV", "ICSA", "NASDAQ100", "SP500", "DCOILWTICO"]
    print("Tải FRED song song...", flush=True)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        for s_, v in zip(names, ex.map(lambda n: safe(fred, n, log=log), names)):
            if v: F[s_] = v
    print(f"FRED: {len(F)}/{len(names)} chuỗi", flush=True)
    # FRED hay chặn máy chủ GitHub: số thị trường lấy dự phòng từ Yahoo
    for k, sym in [("DGS10", "^TNX"), ("NASDAQ100", "^NDX"), ("SP500", "^GSPC"), ("DCOILWTICO", "CL=F")]:
        if k not in F:
            v = safe(yahoo, sym, log=log)
            if v: F[k] = v
    print(f"Sau dự phòng Yahoo: {len(F)} chuỗi", flush=True)

    oldctx = {c["key"]: c for c in old.get("context", [])}
    trend, tinfo = ctx_trend(F.get("NASDAQ100", []))
    newctx = {"fed": safe(ctx_fed, F.get("DFEDTARU", []), log=log),
              "yields": safe(ctx_yields, F.get("DGS10", []), log=log),
              "inflation": safe(ctx_infl, F.get("CPILFESL", []), F.get("CPIAUCSL", []), log=log),
              "ai": safe(ctx_ai, F.get("NASDAQ100", []), F.get("SP500", []), log=log),
              "trend": trend,
              "other": safe(ctx_other, F.get("DCOILWTICO", []), log=log)}
    context = [newctx[k] or oldctx.get(k) or {"key": k, "score": 0, "status": "Chưa lấy được dữ liệu", "why": ""}
               for k in ["fed", "yields", "inflation", "ai", "trend", "other"]]

    # gộp lịch: cũ + lịch chính thức + Forex Factory tuần này
    ev = {}
    def put(e):
        k = (e["key"], e["date"]) if e["key"] not in ("OTHER", "SPECIAL") else (e["name"], e["date"])
        cur = ev.get(k, {})
        merged = {**cur, **{x: y for x, y in e.items() if y not in (None, "")}}
        for x in ("previous", "forecast", "actual", "manual", "note"):
            merged.setdefault(x, None if x != "note" else "")
        ev[k] = merged
    for e in old.get("events", []): put(e)
    for e in sched: put({**{"previous": None, "forecast": None, "actual": None, "manual": None, "note": ""}, **e})
    ffev, span = [], None
    for wk in ("thisweek", "nextweek"):   # tuần này và tuần sau, tự có mà không cần sửa lịch tay
        # lịch tuần sau Forex Factory thường chỉ có từ cuối tuần -> 404 trước đó là bình thường, không ghi lỗi
        js = safe(lambda: json.loads(get(f"https://nfs.faireconomy.media/ff_calendar_{wk}.json")), log=(log if wk == "thisweek" else []))
        if js:
            pe = parse_ff(js); ffev += pe
            for e in pe: put(e)
            ds = [datetime.fromisoformat(x["date"]).astimezone(timezone.utc) for x in js if x.get("date")]
            if ds:
                a, b = min(ds), max(ds)
                span = (min(span[0], a), max(span[1], b)) if span else (a, b)
    try: spc = json.load(open(os.path.join(ROOT, "special.json"), encoding="utf-8"))
    except Exception: spc = []
    za = zone_sync(ffev, span, spc)

    now = datetime.now(VN)
    for e in ev.values():
        rel = date.fromisoformat(e["date"])
        released = datetime.fromisoformat(f'{e["date"]}T{e.get("time") or "23:59"}').replace(tzinfo=VN) <= now
        if released and e.get("actual") is None and e["key"] not in ("FED_TONE", "EARNINGS", "OTHER"):
            a = actual_from_fred(e["key"], rel, F)
            if a is not None: e["actual"] = a

    # kiểm định tin mạnh: NAS (hợp đồng tương lai NQ) và vàng (GC) chạy bao nhiêu trong 48 giờ sau tin
    bars = {"nas": safe(yahoo_1h, "NQ=F", log=log) or [], "gold": safe(yahoo_1h, "GC=F", log=log) or []}
    for e in ev.values():
        if e["key"] not in STRONG or e.get("move", {}).get("done"):
            continue
        tm = e.get("time") or ""
        if not re.match(r"^\d\d:\d\d$", tm):
            continue
        t_utc = datetime.fromisoformat(f'{e["date"]}T{tm}').replace(tzinfo=VN).astimezone(timezone.utc)
        if t_utc > datetime.now(timezone.utc) - timedelta(hours=48):
            continue
        mv = {a: move48(b, t_utc) for a, b in bars.items() if b}
        if mv and all(mv.get(a) for a in ("nas", "gold")):
            e["move"] = {**mv, "done": True}

    archive_events(ev, log)

    lo, hi = (now - timedelta(days=21)).strftime("%Y-%m-%d"), (now + timedelta(days=45)).strftime("%Y-%m-%d")
    events = sorted([e for e in ev.values() if lo <= e["date"] <= hi], key=lambda e: (e["date"], e.get("time") or ""))

    nw = safe(news, log=log) or old.get("news", [])

    # ----- vàng -----
    og = old.get("gold", {})
    goldpx = first_ok(log, (yahoo, "GC=F"), (stooq, "xauusd"))
    usd = first_ok(log, (yahoo, "DX-Y.NYB"), (fred, "DTWEXBGS"))
    gtrend, ginfo = ctx_gold_trend(goldpx)
    oldg = {c["key"]: c for c in og.get("context", [])}
    gnew = {"fed": newctx["fed"], "yields": newctx["yields"], "inflation": newctx["inflation"],
            "usd": safe(ctx_usd, usd, log=log), "trend": gtrend, "other": safe(ctx_gold_risk, F.get("DCOILWTICO", []), newctx["fed"], log=log)}
    gctx = [gnew[k] or oldg.get(k) or {"key": k, "score": 0, "status": "Chưa lấy được dữ liệu", "why": ""}
            for k in ["fed", "yields", "inflation", "usd", "trend", "other"]]
    gnews = safe(news, "gold+price", log=log) or og.get("news", [])
    gsum = sum(c["score"] for c in gctx)
    ctxsum = sum(c["score"] for c in context)
    hist = old.get("history", [])
    hist = [h for h in hist if h["date"] != now.strftime("%Y-%m-%d")] + [{"date": now.strftime("%Y-%m-%d"), "ctx": ctxsum, "gold": gsum}]
    data = {"asOf": now.strftime("%d/%m/%Y %H:%M"), "updatedMs": int(now.timestamp() * 1000),
            "context": context, "events": events, "news": nw, "trendInfo": tinfo,
            "gold": {"context": gctx, "news": gnews, "trendInfo": ginfo}, "history": hist[-400:],
            "zone": za if za is not None else old.get("zone", {}),
            "log": log[-20:], "sources": [
                {"title": "Forex Factory – lịch tin tuần này", "url": "https://www.forexfactory.com/calendar"},
                {"title": "FRED – dữ liệu kinh tế Fed St. Louis", "url": "https://fred.stlouisfed.org/"},
                {"title": "Google News – tin Nasdaq", "url": "https://news.google.com/search?q=Nasdaq%20stocks"},
                {"title": "Yahoo Finance – giá vàng (GC=F) và chỉ số USD", "url": "https://finance.yahoo.com/quote/GC=F/"}]}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"OK {data['asOf']} ctx={ctxsum} gold={gsum} events={len(events)} news={len(nw)} errors={len(log)}")
    for l in log: print("  !", l)

if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)   # không chờ các luồng tải bị treo
