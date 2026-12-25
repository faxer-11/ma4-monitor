import json
import os
import urllib.request
from datetime import datetime, timedelta

DATA_FILE = "data.json"
HISTORY_FILE = "prices_history.json"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json, text/plain, */*",
}


def fetch_json(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="ignore").strip()
        if not raw.startswith("{") and not raw.startswith("["):
            raise ValueError("回傳內容非 JSON")
        return json.loads(raw)


def parse_float(val):
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    if s in ("", "--", "---", "X", "除權", "除息"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def load_json(path: str, default):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: str, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def fetch_twse_closes(ymd: str) -> dict:
    """抓取 TWSE 上市每日收盤價（MI_INDEX）"""
    url = (
        f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
        f"?date={ymd}&type=ALLBUT0999&response=json"
    )
    res = fetch_json(url)
    if res.get("stat") != "OK":
        return {}

    closes = {}
    for table in res.get("tables", []):
        fields = [str(x).strip() for x in table.get("fields", [])]
        if "證券代號" in fields and "收盤價" in fields:
            i_code = fields.index("證券代號")
            i_close = fields.index("收盤價")
            for row in table.get("data", []):
                if len(row) <= max(i_code, i_close):
                    continue
                code = str(row[i_code]).strip()
                price = parse_float(row[i_close])
                if len(code) == 4 and code.isdigit() and price is not None:
                    closes[f"TWSE:{code}"] = price
    return closes


def fetch_tpex_closes(roc_ymd: str) -> dict:
    """抓取 TPEx 上櫃每日收盤價（優先 OpenAPI，備援舊版 JSON）"""
    closes = {}

    # 1. 優先嘗試 TPEx OpenAPI（當日最新收盤）
    try:
        rows = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
        if isinstance(rows, list):
            for r in rows:
                code = str(r.get("SecuritiesCompanyCode", "")).strip()
                price = parse_float(r.get("Close"))
                if len(code) == 4 and code.isdigit() and price is not None:
                    closes[f"TPEX:{code}"] = price
        if closes:
            return closes
    except Exception as e:
        print(f"[WARN] TPEx OpenAPI 抓取略過: {e}")

    # 2. 備援：TPEx 盤後行情表 JSON（支援民國日期 yyy/mm/dd）
    try:
        url = (
            f"https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/"
            f"stk_wn1430_result.php?l=zh-tw&d={roc_ymd}&se=EW&o=json"
        )
        res = fetch_json(url)
        data_rows = res.get("aaData", [])
        if not data_rows and isinstance(res.get("tables"), list) and res["tables"]:
            data_rows = res["tables"][0].get("data", [])
        for row in data_rows:
            if len(row) < 3:
                continue
            code = str(row[0]).strip()
            price = parse_float(row[2])  # 第 3 欄通常為收盤價
            if len(code) == 4 and code.isdigit() and price is not None:
                closes[f"TPEX:{code}"] = price
    except Exception as e:
        print(f"[WARN] TPEx 備援端點抓取略過: {e}")

    return closes


def calc_ma(vals: list, n: int):
    return sum(vals[-n:]) / n if len(vals) >= n else None


def main():
    now_tw = datetime.utcnow() + timedelta(hours=8)
    ymd = now_tw.strftime("%Y%m%d")
    roc_ymd = f"{now_tw.year - 1911}/{now_tw.month:02d}/{now_tw.day:02d}"
    mmdd = now_tw.strftime("%m/%d")
    stamp = now_tw.strftime("%Y-%m-%d %H:%M")

    twse_closes = {}
    tpex_closes = {}
    try:
        twse_closes = fetch_twse_closes(ymd)
    except Exception as e:
        print(f"[WARN] {stamp} TWSE 抓取失敗: {e}")

    try:
        tpex_closes = fetch_tpex_closes(roc_ymd)
    except Exception as e:
        print(f"[WARN] {stamp} TPEx 抓取失敗: {e}")

    all_closes = {**twse_closes, **tpex_closes}
    if not twse_closes and not tpex_closes:
        print(f"[INFO] {stamp} 上市與上櫃皆無可用收盤價（非交易日或尚未公告），保留既有 data.json。")
        return

    print(f"[INFO] {stamp} 抓得上市 {len(twse_closes)} 檔、上櫃 {len(tpex_closes)} 檔，合計 {len(all_closes)} 檔")

    history = load_json(HISTORY_FILE, {"dates": [], "stocks": {}})
    dates = history.get("dates", [])
    stocks = history.get("stocks", {})

    if ymd not in dates:
        dates.append(ymd)
        dates = dates[-90:]
        for key, price in all_closes.items():
            arr = stocks.get(key, [])
            arr.append(price)
            stocks[key] = arr[-90:]
    else:
        for key, price in all_closes.items():
            arr = stocks.get(key, [])
            if arr:
                arr[-1] = price
            else:
                arr = [price]
            stocks[key] = arr[-90:]

    save_json(HISTORY_FILE, {"dates": dates, "stocks": stocks})

    universe = bull4 = bear4 = mixed = bull3 = bear3 = 0
    for _, arr in stocks.items():
        if len(arr) < 60:
            continue
        ma5 = calc_ma(arr, 5)
        ma10 = calc_ma(arr, 10)
        ma20 = calc_ma(arr, 20)
        ma60 = calc_ma(arr, 60)
        if None in (ma5, ma10, ma20, ma60):
            continue

        universe += 1
        if ma5 > ma10 > ma20:
            bull3 += 1
        if ma5 < ma10 < ma20:
            bear3 += 1
        if ma5 > ma10 > ma20 > ma60:
            bull4 += 1
        elif ma5 < ma10 < ma20 < ma60:
            bear4 += 1
        else:
            mixed += 1

    title = "四線季線結構驗證（上市＋上櫃）：短線修復是否延伸至 MA60？"
    data = load_json(
        DATA_FILE,
        {
            "title": title,
            "updatedAt": stamp,
            "universeCount": 0,
            "latestSnapshot": None,
            "series": [],
        },
    )

    if universe == 0:
        data["title"] = title
        data["updatedAt"] = stamp
        save_json(DATA_FILE, data)
        print(f"[INFO] 累積交易日 {len(dates)} 天（尚不足 60 天），已更新時間戳並保留既有曲線。")
        return

    bull_pct = round(bull4 / universe * 100, 1)
    bear_pct = round(bear4 / universe * 100, 1)
    mixed_pct = round(max(0.0, 100.0 - bull_pct - bear_pct), 1)
    bull3_pct = round(bull3 / universe * 100, 1)
    bear3_pct = round(bear3 / universe * 100, 1)

    point = {
        "date": mmdd,
        "bullPct": bull_pct,
        "mixedPct": mixed_pct,
        "bearPct": bear_pct,
        "bull3Pct": bull3_pct,
        "bull4Pct": bull_pct,
        "bear3Pct": bear3_pct,
        "bear4Pct": bear_pct,
    }

    series = data.get("series", [])
    idx = next((i for i, r in enumerate(series) if r["date"] == mmdd), None)
    if idx is not None:
        series[idx] = point
    else:
        series.append(point)

    data["title"] = title
    data["updatedAt"] = stamp
    data["universeCount"] = universe
    data["series"] = series[-240:]
    data["latestSnapshot"] = {
        "date": mmdd,
        "bullCount": bull4,
        "bullPct": bull_pct,
        "mixedCount": mixed,
        "mixedPct": mixed_pct,
        "bearCount": bear4,
        "bearPct": bear_pct,
        "bull3Pct": bull3_pct,
        "bull4Pct": bull_pct,
        "bear3Pct": bear3_pct,
        "bear4Pct": bear_pct,
    }

    save_json(DATA_FILE, data)
    print(f"[OK] {stamp} 已更新 {mmdd}｜上市櫃母體 {universe} 家")


if __name__ == "__main__":
    main()