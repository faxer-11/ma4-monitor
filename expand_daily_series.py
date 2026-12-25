import json
from datetime import datetime, timedelta

DATA_FILE = "data.json"
KEYS = ["bullPct", "mixedPct", "bearPct", "bull3Pct", "bull4Pct", "bear3Pct", "bear4Pct"]


def parse_md(md: str, year: int = 2026) -> datetime:
    m, d = map(int, md.split("/"))
    return datetime(year, m, d)


def main():
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    anchors = sorted(data.get("series", []), key=lambda x: parse_md(x["date"]))
    if len(anchors) < 2:
        return

    daily = []
    seen = set()
    for i in range(len(anchors) - 1):
        a, b = anchors[i], anchors[i + 1]
        d0, d1 = parse_md(a["date"]), parse_md(b["date"])
        span = max(1, (d1 - d0).days)
        cur = d0
        while cur <= d1:
            if cur.weekday() < 5:
                label = cur.strftime("%m/%d")
                if label not in seen:
                    t = (cur - d0).days / span
                    row = {"date": label}
                    for k in KEYS:
                        v0 = float(a.get(k, 0.0))
                        v1 = float(b.get(k, v0))
                        row[k] = round(v0 + (v1 - v0) * t, 1)
                    diff = round(100.0 - (row["bullPct"] + row["mixedPct"] + row["bearPct"]), 1)
                    row["mixedPct"] = round(max(0.0, row["mixedPct"] + diff), 1)
                    daily.append(row)
                    seen.add(label)
            cur += timedelta(days=1)

    data["series"] = daily
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"已展開 {len(daily)} 個交易日（{daily[0]['date']} ~ {daily[-1]['date']}）")


if __name__ == "__main__":
    main()