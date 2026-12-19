"""Tạo docs/NEWS_ZONE.pine từ pine/NEWS_ZONE.template.pine + zone_schedule.json."""
import json, os
ROOT = os.path.dirname(os.path.abspath(__file__))
CODE = {"CPI": 1, "FED": 2, "SPECIAL": 3, "NFP": 4}

def build():
    z = json.load(open(os.path.join(ROOT, "zone_schedule.json"), encoding="utf-8"))
    ev = sorted(z["events"], key=lambda e: e["utc"])
    rows = []
    for e in ev:
        d, t = e["utc"].split("T"); y, mo, da = map(int, d.split("-")); h, mi = map(int, t.split(":"))
        rows.append(f'    array.push(evT, timestamp("UTC", {y}, {mo}, {da}, {h}, {mi})), array.push(evK, {CODE[e["k"]]})')
    tpl = open(os.path.join(ROOT, "pine", "NEWS_ZONE.template.pine"), encoding="utf-8").read()
    out = tpl.replace("@@EVENTS@@", "\n".join(rows)).replace("@@VER@@", z["version"])
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    open(os.path.join(ROOT, "docs", "NEWS_ZONE.pine"), "w", encoding="utf-8").write(out)
    return out

if __name__ == "__main__":
    print(len(build().splitlines()), "dòng")
