"""Tính ngược điểm bối cảnh theo tháng cho năm 2026 và so với giá thực tế.

Chạy trên GitHub Actions (cần mạng, dùng FRED_KEY). Ghi kết quả ra docs/monthly.json.
Điểm "đầu tháng" chỉ dùng dữ liệu có trước ngày 1 của tháng đó (CPI tính trễ 45 ngày
vì CPI tháng X công bố giữa tháng X+1), nên đây là dự báo thật, không nhìn trước tương lai.
Điểm tin không tính ngược được vì nguồn miễn phí không lưu dự báo cũ.
"""
import json, os, sys
from datetime import date, timedelta
import update as U


def yahoo5(sym):
    js = json.loads(U.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{U.urllib.parse.quote(sym)}?range=5y&interval=1d"))
    r = js["chart"]["result"][0]
    out = []
    for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]):
        if c is not None:
            out.append((U.datetime.fromtimestamp(t, U.timezone.utc).date(), float(c)))
    return out


def yahoo_hl(sym):
    js = json.loads(U.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{U.urllib.parse.quote(sym)}?range=5y&interval=1d"))
    r = js["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"]):
        if None not in (o, h, l, c):
            out.append((U.datetime.fromtimestamp(t, U.timezone.utc).date(), o, h, l, c))
    return out


def fed2(s):
    """Fed theo kỳ vọng thị trường: lợi suất 2 năm thay đổi trong 1 tháng."""
    if len(s) < 30: return None
    ch = s[-1][1] - [v for x, v in s if x <= s[-1][0] - timedelta(days=30)][-1]
    sc = -2 if ch >= 0.25 else -1 if ch >= 0.10 else 2 if ch <= -0.25 else 1 if ch <= -0.10 else 0
    return {"score": sc}


def trend50(px):
    """Xu hướng nhanh: giá so với EMA50 ngày và mức tăng giảm 1 tháng."""
    if len(px) < 80: return None
    c = [v for _, v in px]; e = U.ema(c, 50)[-1]; m1 = U.pct(c[-1], c[-22])
    if c[-1] < e: sc = -2 if m1 < -3 else -1
    else: sc = 2 if m1 > 3 else 1
    return {"score": sc}


def upto(s, d, lag=0):
    """Phần chuỗi có sẵn tại ngày d (bỏ quan sát công bố sau d)."""
    return [(x, v) for x, v in s if x + timedelta(days=lag) < d]


def close_on(s, d):
    """Giá đóng cửa gần nhất trước ngày d."""
    v = [p for x, p in s if x < d]
    return v[-1] if v else None


def score(c):
    return c["score"] if c else 0


def level(t):
    return ("Giảm mạnh" if t <= -6 else "Nghiêng giảm" if t <= -3 else "Trung tính" if t <= 2
            else "Nghiêng tăng" if t <= 5 else "Tăng mạnh")


def ctx_at(S, d):
    fedc = U.ctx_fed(upto(S["fed"], d))
    common = {
        "fed": fedc,
        "yields": U.ctx_yields(upto(S["y10"], d)),
        "inflation": U.ctx_infl(upto(S["core"], d, 45), upto(S["head"], d, 45)),
    }
    nas = dict(common)
    nas["ai"] = U.ctx_ai(upto(S["ndx"], d), upto(S["spx"], d))
    nas["trend"] = U.ctx_trend(upto(S["ndx"], d))[0]
    nas["other"] = U.ctx_other(upto(S["oil"], d))
    gold = dict(common)
    gold["usd"] = U.ctx_usd(upto(S["usd"], d))
    gold["trend"] = U.ctx_gold_trend(upto(S["gold"], d))[0]
    gold["other"] = U.ctx_gold_risk(upto(S["oil"], d), fedc)
    pack = lambda m: {k: score(v) for k, v in m.items()}
    # bản B: Fed theo lợi suất 2 năm; bản C: B + xu hướng EMA50
    f2 = score(fed2(upto(S["y2"], d)))
    nB = {**pack(nas), "fed": f2}; gB = {**pack(gold), "fed": f2}
    nC = {**nB, "trend": score(trend50(upto(S["ndx"], d)))}; gC = {**gB, "trend": score(trend50(upto(S["gold"], d)))}
    return pack(nas), pack(gold), {"B": (nB, gB), "C": (nC, gC)}


def main():
    log = []
    S = {}
    S["fed"] = U.safe(U.fred, "DFEDTARU", log=log) or []
    S["y2"] = U.safe(U.fred, "DGS2", log=log) or []
    S["ndxhl"] = U.safe(yahoo_hl, "^NDX", log=log) or []
    S["goldhl"] = U.safe(yahoo_hl, "GC=F", log=log) or []
    S["y10"] = U.safe(U.fred, "DGS10", log=log) or U.safe(yahoo5, "^TNX", log=log) or []
    S["core"] = U.safe(U.fred, "CPILFESL", log=log) or []
    S["head"] = U.safe(U.fred, "CPIAUCSL", log=log) or []
    S["oil"] = U.safe(U.fred, "DCOILWTICO", log=log) or U.safe(yahoo5, "CL=F", log=log) or []
    S["ndx"] = U.safe(yahoo5, "^NDX", log=log) or U.safe(U.fred, "NASDAQ100", log=log) or []
    S["spx"] = U.safe(yahoo5, "^GSPC", log=log) or U.safe(U.fred, "SP500", log=log) or []
    S["gold"] = U.safe(yahoo5, "GC=F", log=log) or []
    S["usd"] = U.safe(yahoo5, "DX-Y.NYB", log=log) or U.safe(U.fred, "DTWEXBGS", log=log) or []
    print({k: len(v) for k, v in S.items()}, flush=True)

    rows = []
    today = date.today()
    for m in range(1, 13):
        d0 = date(2026, m, 1)
        if d0 > today:
            break
        d1 = date(2026 + (m == 12), m % 12 + 1, 1)
        n0, g0, var0 = ctx_at(S, d0)
        n1, g1, _ = ctx_at(S, min(d1, today + timedelta(days=1)))
        row = {"month": f"2026-{m:02d}", "partial": d1 > today}
        for key, a0, a1, px in (("nas", n0, n1, S["ndx"]), ("gold", g0, g1, S["gold"])):
            p0 = close_on(px, d0); p1 = close_on(px, min(d1, today + timedelta(days=1)))
            inm = [v for x, v in px if d0 <= x < d1]
            ret = U.pct(p1, p0) if p0 and p1 else None
            rng = U.pct(max(inm), min(inm)) if inm else None
            t0 = sum(a0.values()); t1 = sum(a1.values())
            hit = None
            if ret is not None and abs(t0) >= 3:
                hit = (t0 > 0) == (ret > 0)
            row[key] = {"start": t0, "end": t1, "startLevel": level(t0), "factorsStart": a0, "factorsEnd": a1,
                        "ret": round(ret, 2) if ret is not None else None,
                        "range": round(rng, 2) if rng is not None else None, "hit": hit}
        # kiểm tra từng bản chấm: giá có đi đúng hướng, và có đi đủ xa không
        row["test"] = {}
        for key, hl in (("nas", S["ndxhl"]), ("gold", S["goldhl"])):
            bars = [b for b in hl if d0 <= b[0] < d1]
            if not bars: continue
            o = bars[0][1]
            up = U.pct(max(b[2] for b in bars), o); dn = -U.pct(min(b[3] for b in bars), o)
            ret = U.pct(bars[-1][4], o)
            for name, tot in (("A", sum((n0 if key == "nas" else g0).values())),
                              ("B", sum(var0["B"][0 if key == "nas" else 1].values())),
                              ("C", sum(var0["C"][0 if key == "nas" else 1].values()))):
                side = 1 if tot >= 3 else -1 if tot <= -3 else 0
                fav = up if side > 0 else dn if side < 0 else None
                adv = dn if side > 0 else up if side < 0 else None
                row["test"].setdefault(key, {})[name] = {"score": tot, "side": side, "ret": round(ret, 2),
                    "fav": None if fav is None else round(fav, 2), "adv": None if adv is None else round(adv, 2),
                    "dirOK": None if not side else (ret > 0) == (side > 0)}
        rows.append(row)
        print(row["month"], "NAS", row["nas"]["start"], row["nas"]["ret"], "| GOLD", row["gold"]["start"], row["gold"]["ret"], flush=True)

    def summ(key):
        done = [r[key] for r in rows if not r["partial"] and r[key]["ret"] is not None]
        sig = [x for x in done if x["hit"] is not None]
        bucket = lambda f: [x["ret"] for x in done if f(x["start"])]
        avg = lambda v: round(sum(v) / len(v), 2) if v else None
        return {"months": len(done), "signals": len(sig), "hits": sum(x["hit"] for x in sig),
                "avgRetBear": avg(bucket(lambda t: t <= -3)), "nBear": len(bucket(lambda t: t <= -3)),
                "avgRetNeutral": avg(bucket(lambda t: -3 < t < 3)), "nNeutral": len(bucket(lambda t: -3 < t < 3)),
                "avgRetBull": avg(bucket(lambda t: t >= 3)), "nBull": len(bucket(lambda t: t >= 3))}

    out = {"generated": U.datetime.now(U.VN).strftime("%d/%m/%Y %H:%M"), "rows": rows,
           "summary": {"nas": summ("nas"), "gold": summ("gold")}, "log": log}
    json.dump(out, open("docs/monthly.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(out["summary"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
