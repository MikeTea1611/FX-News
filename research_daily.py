"""Xuất dữ liệu nghiên cứu: điểm bối cảnh theo ngày (KHÔNG có xu hướng/EMA) và ngày công bố CPI, NFP.

Fed chấm theo 2 cách để so: theo lần tăng/cắt thật (cũ) và theo lợi suất 2 năm 1 tháng (mới, đi trước).
Chạy trên GitHub Actions, ghi research/ctx_daily.json.
"""
import json, os, sys
from datetime import date, timedelta
import update as U
import backfill as B

START = "2019-01-01"


def fred_long(series):
    js = json.loads(U.get(f"https://api.stlouisfed.org/fred/series/observations?series_id={series}"
                          f"&api_key={U.FRED_KEY}&file_type=json&observation_start={START}", deadline=40))
    out = []
    for o in js.get("observations", []):
        try: out.append((date.fromisoformat(o["date"]), float(o["value"])))
        except (ValueError, KeyError): pass
    return out


def yahoo10(sym):
    js = json.loads(U.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{U.urllib.parse.quote(sym)}?range=10y&interval=1d", deadline=40))
    r = js["chart"]["result"][0]
    return [(U.datetime.fromtimestamp(t, U.timezone.utc).date(), float(c))
            for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c is not None]


def release_dates(rid):
    js = json.loads(U.get(f"https://api.stlouisfed.org/fred/release/dates?release_id={rid}&api_key={U.FRED_KEY}"
                          f"&file_type=json&realtime_start=2021-01-01&include_release_dates_with_no_data=false&limit=1000", deadline=40))
    return sorted({d["date"] for d in js.get("release_dates", [])})


def fed2y(s):
    """Fed theo kỳ vọng thị trường: lợi suất 2 năm thay đổi trong ~1 tháng."""
    if len(s) < 25:
        return None
    ch = s[-1][1] - s[-22][1]
    sc = -2 if ch >= 0.30 else -1 if ch >= 0.12 else 2 if ch <= -0.30 else 1 if ch <= -0.12 else 0
    return {"key": "fed", "score": sc}


def main():
    log = []
    S = {}
    for k, ser in [("fed", "DFEDTARU"), ("y10", "DGS10"), ("y2", "DGS2"), ("core", "CPILFESL"), ("head", "CPIAUCSL"),
                   ("oil", "DCOILWTICO"), ("payems", "PAYEMS")]:
        S[k] = U.safe(fred_long, ser, log=log) or []
    for k, sym in [("ndx", "^NDX"), ("spx", "^GSPC"), ("usd", "DX-Y.NYB")]:
        S[k] = U.safe(yahoo10, sym, log=log) or []
    print({k: len(v) for k, v in S.items()}, flush=True)

    days = []
    d = date(2021, 6, 1)
    while d <= date.today():
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    # cắt dần để chạy nhanh: chỉ số liệu có trước ngày d
    out = []
    sc = lambda c: c["score"] if c else 0
    for d in days:
        up = lambda k, lag=0: B.upto(S[k], d, lag)
        fed_old = U.ctx_fed(up("fed")); fed_new = fed2y(up("y2"))
        y = sc(U.ctx_yields(up("y10"))); inf = sc(U.ctx_infl(up("core", 45), up("head", 45)))
        ai = sc(U.ctx_ai(up("ndx"), up("spx"))); oil = U.ctx_other(up("oil")); usd = sc(U.ctx_usd(up("usd")))
        g_old = U.ctx_gold_risk(up("oil"), fed_old); g_new = U.ctx_gold_risk(up("oil"), fed_new)
        out.append({"d": d.isoformat(), "fedOld": sc(fed_old), "fed2y": sc(fed_new), "y": y, "inf": inf, "ai": ai,
                    "oilNas": sc(oil), "usd": usd, "oilGoldOld": sc(g_old), "oilGold2y": sc(g_new)})
    rel = {"CPI": U.safe(release_dates, 10, log=log) or [], "NFP": U.safe(release_dates, 50, log=log) or []}
    os.makedirs("research", exist_ok=True)
    json.dump({"daily": out, "releases": rel, "payems": [(a.isoformat(), b) for a, b in S["payems"]],
               "core": [(a.isoformat(), b) for a, b in S["core"]], "log": log},
              open("research/ctx_daily.json", "w"), separators=(",", ":"))
    print(len(out), {k: len(v) for k, v in rel.items()}, log, flush=True)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
