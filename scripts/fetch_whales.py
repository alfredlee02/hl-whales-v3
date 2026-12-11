#!/usr/bin/env python3
"""HL 大戶多空監測 — 數據抓取（GitHub Actions 版，完全自給自足，唔靠本機）

只用 Python 標準庫。輸入：
  watchlist.json            監察地址名單（由 build_watchlist.py 每日更新）
  data/whales.json          上一次嘅輸出（用嚟計倉位變化 = 網站版 alert）
  HL API                    metaAndAssetCtxs + clearinghouseState（每個地址一次）

輸出：data/whales.json
"""
import datetime
import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WATCH = ROOT / "watchlist.json"
OUT = ROOT / "data" / "whales.json"
API = "https://api.hyperliquid.xyz/info"
HKT = datetime.timezone(datetime.timedelta(hours=8))
CHANGE_MIN_USD = 500_000     # 倉位變化名目門檻（對齊本機 daemon 嘅 NET_MIN_USD）
MAX_CHANGES = 120
MAX_POSITIONS = 2000   # 2026-12-07 修正：原本寫死 300，令 980 測試實際只抓 300 個


def post(payload, timeout=20):
    req = urllib.request.Request(
        API, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "hl-whales-site/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def hkt(ms):
    try:
        return datetime.datetime.fromtimestamp(ms / 1000, HKT).strftime("%Y-%m-%d %H:%M HKT")
    except Exception:
        return None


def short(a):
    return a[:8] + "…" + a[-4:] if len(a) > 14 else a


def load(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def fetch_ctx():
    try:
        data = post({"type": "metaAndAssetCtxs"})
        meta, ctxs = data[0], data[1]
        for name, c in zip(meta.get("universe", []), ctxs):
            if name.get("name") == "BTC":
                return c
    except Exception as exc:
        print(f"WARN metaAndAssetCtxs failed: {exc}", file=sys.stderr)
    return {}


def fetch_addr(addr):
    try:
        st = post({"type": "clearinghouseState", "user": addr})
    except Exception:
        return addr, "FAIL"
    sz, liq, entry = 0.0, 0.0, 0.0
    for ap in st.get("assetPositions") or []:
        p = ap.get("position") or {}
        if p.get("coin") == "BTC":
            sz = float(p.get("szi") or 0)
            liq = float(p.get("liquidationPx") or 0)
            entry = float(p.get("entryPx") or 0)
    acct = float((st.get("marginSummary") or {}).get("accountValue") or 0)
    return addr, {"sz": sz, "liq": liq, "entry": entry, "acct": acct}


def kind_of(before, after):
    if before <= 0 and after > 0:
        return "🟢 新開多"
    if before > 0 and after > 0:
        return "🟢 加多" if after > before else "🔴 減多"
    if before > 0 and after == 0:
        return "⛔ 平多"
    if before > 0 and after < 0:
        return "🔴 翻空"
    if before < 0 and after < 0:
        return "🔴 加空" if after < before else "🔵 減空"
    if before == 0 and after < 0:
        return "🔴 開空"
    if before < 0 and after == 0:
        return "⛔ 平空"
    return "🔴 變倉"


def main():
    wl = load(WATCH, {})
    addrs = [a.lower() for a in (wl.get("addresses") or [])][:MAX_POSITIONS]
    if not addrs:
        print("ERROR: watchlist.json 冇地址", file=sys.stderr)
        return 1

    ctx = fetch_ctx()
    mark = float(ctx.get("markPx") or 0)
    oracle = float(ctx.get("oraclePx") or 0)
    oi = float(ctx.get("openInterest") or 0)
    funding = float(ctx.get("funding") or 0)

    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(fetch_addr, addrs))

    prev = load(OUT, {})
    prev_pos = {p["addr"]: float(p.get("sz") or 0) for p in (prev.get("positions") or [])}
    prev_changes = prev.get("changes") or []

    rows, changes = [], []
    now_ms = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)

    prev_rows = {p["addr"]: p for p in (prev.get("positions") or [])}
    n_fail = 0
    for addr, d in results:
        if d == "FAIL" or d is None:
            # 2026-12-07：抓唔到就沿用上次數據並標記 stale，避免下次出現時被當成「新開倉」
            n_fail += 1
            old = prev_rows.get(addr)
            if not old:
                continue
            rows.append({**old, "stale": True})
            continue
        sz = d["sz"]
        notional = abs(sz) * (mark or 0)
        rows.append({
            "stale": False,
            "addr": addr,
            "short": short(addr),
            "sz": round(sz, 4),
            "side": "long" if sz > 0 else ("short" if sz < 0 else "flat"),
            "entry": round(d["entry"], 2) if d["entry"] else None,
            "notional": round(notional, 2),
            "acct": round(d["acct"], 2),
            "lev": round(notional / d["acct"], 2) if d["acct"] > 0 else None,
            "liq": round(d["liq"], 2) if d["liq"] else None,
            "liq_dist_pct": round((d["liq"] / mark - 1) * 100, 2) if (d["liq"] and mark) else None,
        })
        before = prev_pos.get(addr, 0.0)
        delta = sz - before
        if abs(delta) * (mark or 0) >= CHANGE_MIN_USD:
            changes.append({
                "ts": now_ms,
                "hkt": hkt(now_ms),
                "addr": short(addr),
                "kind": kind_of(before, sz),
                "before": round(before, 2),
                "after": round(sz, 2),
                "sz": round(delta, 2),
                "px": round(mark, 0) if mark else None,
                "notional": round(abs(delta) * (mark or 0), 2),
                "acct": round(d["acct"], 2),
                "liq": round(d["liq"], 2) if d["liq"] else None,
            })

    rows.sort(key=lambda r: -r["notional"])
    longs = sum(r["notional"] for r in rows if r["sz"] > 0)
    shorts = sum(r["notional"] for r in rows if r["sz"] < 0)

    all_changes = (changes + prev_changes)[:MAX_CHANGES]

    out = {
        "generated_hkt": datetime.datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S HKT"),
        "watchlist": {
            "count": len(rows),
            "built": wl.get("built"),
            "live_rows": wl.get("live_rows"),
            "total_rows": wl.get("total_rows"),
            "top_n": wl.get("top_n"),
        },
        "market": {
            "mark_px": mark,
            "oracle_px": oracle,
            "premium_pct": round(float(ctx.get("premium") or 0) * 100, 4),
            "open_interest_btc": round(oi, 2),
            "open_interest_usd": round(oi * mark, 2),
            "funding_hourly_pct": round(funding * 100, 5),
            "funding_annual_pct": round(funding * 24 * 365 * 100, 2),
            "day_ntl_vlm_usd": round(float(ctx.get("dayNtlVlm") or 0), 2),
        },
        "aggregate": {
            "n_long": sum(1 for r in rows if r["sz"] > 0),
            "n_short": sum(1 for r in rows if r["sz"] < 0),
            "n_flat": sum(1 for r in rows if r["sz"] == 0),
            "long_notional": round(longs, 2),
            "short_notional": round(shorts, 2),
            "net_notional": round(longs - shorts, 2),
            "long_short_ratio": round(longs / shorts, 3) if shorts else None,
        },
        "positions": rows,
        "changes": all_changes,
        "note": "perp 倉位 diff，非實貨、亦非淨方向（同一地址可滾倉／對沖）；HL 係對手盤平台，總多＝總空",
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"OK positions={len(rows)} fetch_fail={n_fail} new_changes={len(changes)} total_changes={len(all_changes)} mark={mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
