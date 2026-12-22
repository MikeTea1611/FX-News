"""Tính lại điểm bối cảnh theo ngày (NAS và vàng) cho 120 ngày gần nhất bằng đúng luật chấm hiện tại,
ghi vào history trong docs/data.json. Chỉ chạy 1 lần cho mỗi phiên bản luật (VER), các lần sau bỏ qua ngay.
Chạy trên GitHub Actions trước update.py (cần mạng, FRED_KEY)."""
import json, os, sys
from datetime import date, timedelta

VER = 2            # tăng số này khi đổi luật chấm để tính lại toàn bộ lịch sử
DAYS = 120
FLAG = "docs/hist_backfill.json"
OUT = "docs/data.json"


def main():
    try:
        if json.load(open(FLAG, encoding="utf-8")).get("ver") == VER:
            print("history da tinh lai, bo qua"); return
    except Exception:
        pass
    import update as U, backfill as B
    log = []
    S = {}
    S["fed"] = U.safe(U.fred, "DFEDTARU", log=log) or []
    S["y2"] = []
    S["y10"] = U.safe(U.fred, "DGS10", log=log) or U.safe(B.yahoo5, "^TNX", log=log) or []
    S["core"] = U.safe(U.fred, "CPILFESL", log=log) or []
    S["head"] = U.safe(U.fred, "CPIAUCSL", log=log) or []
    S["oil"] = U.safe(U.fred, "DCOILWTICO", log=log) or U.safe(B.yahoo5, "CL=F", log=log) or []
    S["ndx"] = U.safe(B.yahoo5, "^NDX", log=log) or U.safe(U.fred, "NASDAQ100", log=log) or []
    S["spx"] = U.safe(B.yahoo5, "^GSPC", log=log) or U.safe(U.fred, "SP500", log=log) or []
    S["gold"] = U.safe(B.yahoo5, "GC=F", log=log) or []
    S["usd"] = U.safe(B.yahoo5, "DX-Y.NYB", log=log) or U.safe(U.fred, "DTWEXBGS", log=log) or []
    n = {k: len(v) for k, v in S.items()}
    print(n, log, flush=True)
    if min(v for k, v in n.items() if k != "y2") == 0:
        print("thieu du lieu, de lan sau tinh lai"); return
    today = U.datetime.now(U.VN).date()
    rows = []
    for k in range(DAYS, 0, -1):
        d = today - timedelta(days=k)
        nas, gold, _ = B.ctx_at(S, d + timedelta(days=1))   # dữ liệu có đến hết ngày d
        rows.append({"date": d.isoformat(), "ctx": sum(nas.values()), "gold": sum(gold.values()), "bf": 1})
    data = json.load(open(OUT, encoding="utf-8"))
    keep = [h for h in data.get("history", []) if h["date"] >= today.isoformat()]
    data["history"] = rows + keep
    json.dump(data, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"ver": VER, "at": U.datetime.now(U.VN).strftime("%d/%m/%Y %H:%M"), "days": DAYS},
              open(FLAG, "w", encoding="utf-8"), ensure_ascii=False)
    print("da tinh lai", len(rows), "ngay:", rows[0], rows[-1], flush=True)


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
