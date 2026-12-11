#!/usr/bin/env python3
"""多空雷達 — 官方 cohort + 清算觀察（GitHub Actions 版，自給自足，只用 stdlib）

數據源（全部 Hyperliquid 公開）：
  1) POST /info {"type":"metaAndAssetCtxs"}            → BTC mark / oracle / premium / OI / funding / 24h 成交量
  2) GET  aggregator .../coin-position-breakdown-by-cohort.json → 16 個官方 cohort（size 帶 + PnL 帶）
  3) GET  aggregator .../positions.json                  → 最大倉位樣本（含清算價、槓桿、未實現 PnL、profile）

輸出：data/radar.json
"""
import datetime
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "radar.json"
API = "https://api.hyperliquid.xyz/info"
AGG = "https://dw3ji7n7thadj.cloudfront.net/aggregator/assets/BTC"
HKT = datetime.timezone(datetime.timedelta(hours=8))
UA = {"User-Agent": "hl-radar-site/1.0"}


def post(payload, timeout=20):
    req = urllib.request.Request(
        API, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **UA},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def get(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d


def fetch_market():
    try:
        data = post({"type": "metaAndAssetCtxs"})
        meta, ctxs = data[0], data[1]
        for name, c in zip(meta.get("universe", []), ctxs):
            if name.get("name") == "BTC":
                mark = f(c.get("markPx"))
                oi = f(c.get("openInterest"))
                funding = f(c.get("funding"))
                return {
                    "mark_px": mark,
                    "oracle_px": f(c.get("oraclePx")),
                    "premium_pct": round(f(c.get("premium")) * 100, 4),
                    "open_interest_btc": round(oi, 2),
                    "open_interest_usd": round(oi * mark, 2),
                    "funding_hourly_pct": round(funding * 100, 5),
                    "funding_annual_pct": round(funding * 24 * 365 * 100, 2),
                    "day_ntl_vlm_usd": round(f(c.get("dayNtlVlm")), 2),
                }
    except Exception as exc:
        print(f"WARN market failed: {exc}", file=sys.stderr)
    return {}


def fetch_cohorts():
    try:
        d = get(f"{AGG}/coin-position-breakdown-by-cohort.json")
    except Exception as exc:
        print(f"WARN cohorts failed: {exc}", file=sys.stderr)
        return []
    out = []
    for c in d.get("cohortMetrics") or []:
        seg = c.get("segment") or {}
        gross = f(c.get("totalPositionValue"))
        long_v = f(c.get("totalPositionValueLong"))
        short_v = max(gross - long_v, 0.0)
        past_gross = f(c.get("pastTotalPositionValue"))
        out.append({
            "id": seg.get("id"),
            "name": seg.get("name"),
            "category": seg.get("category"),
            "emoji": seg.get("emoji"),
            "criteria": seg.get("criteria"),
            "long": round(long_v, 2),
            "short": round(short_v, 2),
            "gross": round(gross, 2),
            "net": round(long_v - short_v, 2),
            "count": c.get("positionCount"),
            "past_count": c.get("pastPositionCount"),
            "past_gross": round(past_gross, 2),
            "delta_gross": round(gross - past_gross, 2),
            "near_liq": round(f(c.get("valueCloseToLiquidation")), 2),
            "bias": c.get("bias"),
            "ts": c.get("timestamp"),
        })
    return out


def fetch_positions(mark):
    try:
        d = get(f"{AGG}/positions.json")
    except Exception as exc:
        print(f"WARN positions failed: {exc}", file=sys.stderr)
        return []
    out = []
    for p in d.get("positions") or []:
        liq = f(p.get("liquidationPrice"))
        mk = f(p.get("markPrice")) or mark
        prof = p.get("profile") or {}
        size = f(p.get("size"))
        side = p.get("side")
        # 距清算（不利方向）：多單 = (mark - liq)/mark；空單 = (liq - mark)/mark
        if liq and mk:
            dist = (mk - liq) / mk if side == "long" else (liq - mk) / mk
        else:
            dist = None
        out.append({
            "address": p.get("address"),
            "name": (prof.get("showName") or {}).get("text"),
            "side": side,
            "size": round(size, 4),
            "value": round(abs(f(p.get("value"))), 2),
            "entry": round(f(p.get("entryPrice")), 2),
            "mark": round(mk, 2),
            "liq": round(liq, 2) if liq else None,
            "liq_dist_pct": round(dist * 100, 2) if dist is not None else None,
            "liq_progress": p.get("liquidationProgress"),
            "leverage": p.get("crossLeverage") or p.get("isolatedLeverage"),
            "wallet_leverage": round(f(prof.get("walletLeverage")), 2),
            "unrealized_pnl": round(f(p.get("unrealizedPnl")), 2),
            "funding": round(f(p.get("funding")), 2),
            "open_time": p.get("openTime"),
            "equity": round(f(prof.get("totalEquity")), 2),
            "pnl": round(f(prof.get("pnl")), 2),
            "segments": prof.get("segments"),
            "verified": prof.get("verified"),
        })
    out.sort(key=lambda r: (r["liq_dist_pct"] is None, r["liq_dist_pct"] if r["liq_dist_pct"] is not None else 1e9))
    return out


def main():
    market = fetch_market()
    mark = market.get("mark_px") or 0
    cohorts = fetch_cohorts()
    positions = fetch_positions(mark)

    size_c = [c for c in cohorts if c.get("category") == "size"]
    pnl_c = [c for c in cohorts if c.get("category") == "pnl"]
    tot_long = sum(c["long"] for c in cohorts)
    tot_short = sum(c["short"] for c in cohorts)

    out = {
        "generated_hkt": datetime.datetime.now(HKT).strftime("%Y-%m-%d %H:%M:%S HKT"),
        "market": market,
        "totals": {
            "long": round(tot_long, 2),
            "short": round(tot_short, 2),
            "gross": round(tot_long + tot_short, 2),
            "net": round(tot_long - tot_short, 2),
            "long_share": round(tot_long / (tot_long + tot_short), 4) if (tot_long + tot_short) else None,
            "n_cohorts": len(cohorts),
            "n_positions": sum(c["count"] or 0 for c in cohorts),
        },
        "cohorts_size": size_c,
        "cohorts_pnl": pnl_c,
        "positions": positions,
        "sources": [
            {"name": "HL info API", "what": "metaAndAssetCtxs（mark/oracle/premium/OI/funding/24h 成交量）", "url": API},
            {"name": "HL aggregator cohort", "what": "16 個官方 cohort（size 帶 + PnL 帶）多空名目、倉位數、接近清算金額", "url": f"{AGG}/coin-position-breakdown-by-cohort.json"},
            {"name": "HL aggregator positions", "what": "最大倉位樣本（清算價、槓桿、未實現 PnL、profile）", "url": f"{AGG}/positions.json"},
        ],
        "caveats": [
            "perp 倉位，非實貨；HL 係對手盤平台，總多＝總空",
            "positions.json 只係「最大倉位樣本」（約 10 條），唔係全市場排名",
            "cohort 係官方分類（size 帶 / PnL 帶），唔等於『大戶』定義",
            "唔構成投資建議",
        ],
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"OK cohorts={len(cohorts)} (size {len(size_c)} / pnl {len(pnl_c)}) positions={len(positions)} mark={mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
