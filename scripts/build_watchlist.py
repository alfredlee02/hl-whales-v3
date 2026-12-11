#!/usr/bin/env python3
"""重建 watchlist.json（每日一次；GitHub Actions 用，唔靠本機）

來源：Hyperliquid 公開 leaderboard
  GET https://stats-data.hyperliquid.xyz/Mainnet/leaderboard
篩選：week_vlm > 0 且 accountValue >= MIN_EQUITY_USD（踢走托管／交易所／dust）
排序：按週成交量取頭 TOP_N
"""
import datetime
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "watchlist.json"
LEADER = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
TOP_N = 300
MIN_EQUITY_USD = 1_000_000
HKT = datetime.timezone(datetime.timedelta(hours=8))


def parse_rows(data):
    out, seen = [], set()
    for r in data.get("leaderboardRows", []):
        a = (r.get("ethAddress") or "").lower()
        if not a or a in seen:
            continue
        seen.add(a)
        try:
            av = float(r.get("accountValue") or 0)
        except Exception:
            av = 0.0
        wp = {}
        for kv in (r.get("windowPerformances") or []):
            if isinstance(kv, list) and len(kv) == 2:
                wp[kv[0]] = kv[1] or {}
        out.append({
            "addr": a,
            "acct": av,
            "week_vlm": float((wp.get("week") or {}).get("vlm") or 0),
        })
    return out


def main():
    try:
        with urllib.request.urlopen(LEADER, timeout=120) as r:
            data = json.loads(r.read().decode())
    except Exception as exc:
        print(f"ERROR leaderboard download failed: {exc}", file=sys.stderr)
        return 1

    parsed = parse_rows(data)
    live = [x for x in parsed if x["week_vlm"] > 0 and x["acct"] >= MIN_EQUITY_USD]
    live.sort(key=lambda x: -x["week_vlm"])
    top = live[:TOP_N]

    out = {
        "addresses": [t["addr"] for t in top],
        "built": datetime.datetime.now(HKT).strftime("%Y-%m-%d %H:%M HKT"),
        "top_n": TOP_N,
        "total_rows": len(parsed),
        "live_rows": len(live),
        "mode": "ranked_by_week_vlm",
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"OK rows={len(parsed)} live={len(live)} watching={len(top)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
