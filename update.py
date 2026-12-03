"""Kevin Hoang - CIS 3100 trading system.
Reads trades.csv, pulls real prices from Yahoo Finance, tracks each trade,
and publishes trades.json (the public web service)."""
import json, math, sys
from datetime import datetime, timezone
import numpy as np
import pandas as pd

TRADES_CSV, OUT_JSON = "trades.csv", "trades.json"
TRADER_FIRST, TRADER_LAST = "Kevin", "Hoang"
NYSE_HOLIDAYS = ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
                 "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18",
                 "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06",
                 "2027-11-25", "2027-12-24"]


def planned_end(entry_date, hold_days):
    """Scheduled time-exit date: hold_days-1 trading days after entry (matches the backtest)."""
    return str(np.busday_offset(np.datetime64(pd.Timestamp(entry_date).date()), int(hold_days) - 1,
                                roll="forward", holidays=NYSE_HOLIDAYS))


def manifest_fields(t, row):
    """Required fields from the class TradingManifest schema (stefanbund/3110-f-26)."""
    closed = t.get("state") == "CLOSED"
    t["ticker"] = row.symbol
    t["start_date"] = t.get("entry_date") or str(row.entry_date)
    t["start_price"] = t.get("entry_price") if t.get("entry_price") is not None else t.get("prior_close") or 0.0
    t["end_date"] = t.get("exit_date") if closed else planned_end(row.entry_date, row.hold_days)
    t["target_price"] = t.get("target_price") if t.get("target_price") is not None else t["start_price"]
    t["doi"] = str(row.doi)
    t["initiation_status_metric"] = t.get("first_day_return_pct", 0.0) or 0.0
    mark = t.get("mark_price")
    t["pct_diff_current_vs_target"] = r2((mark / t["target_price"] - 1) * 100) if mark and t["target_price"] else 0.0
    return t


def get_prices(symbol, start):
    import yfinance as yf
    df = yf.download(symbol, start=start, auto_adjust=True, progress=False)
    s = df["Close"]
    if isinstance(s, pd.DataFrame):
        s = s.iloc[:, 0]
    return s.dropna()


def ratios(daily):
    """Annualized Sharpe and Sortino from daily returns (risk-free rate = 0)."""
    daily = pd.Series(daily).dropna()
    if len(daily) < 2 or daily.std() == 0:
        return None, None
    sharpe = daily.mean() / daily.std() * math.sqrt(252)
    down = daily[daily < 0]
    dd = math.sqrt((down ** 2).sum() / len(daily))
    sortino = daily.mean() / dd * math.sqrt(252) if dd > 0 else None
    return round(float(sharpe), 3), (round(float(sortino), 3) if sortino is not None else None)


def r2(x):
    return None if x is None else round(float(x), 2)


def track(row, px):
    entry_date = pd.Timestamp(row.entry_date)
    before = px.loc[:entry_date - pd.Timedelta(days=1)]
    t = {
        "trade_id": row.trade_id, "symbol": row.symbol, "exchange": row.exchange,
        "research_source": row.research_source, "entry_rule": row.entry_rule,
        "signal_date": row.signal_date, "allocation_usd": float(row.allocation_usd),
        "customers": [c.strip() for c in str(row.customers).split(";") if c.strip()],
    }
    if entry_date not in px.index or before.empty:
        t.update(status="NOT DONE", state="WAITING", progress_pct=0.0,
                 note="Entry date not reached yet")
        return t, pd.Series(dtype=float)

    prev, entry = float(before.iloc[-1]), float(px.loc[entry_date])
    t.update(prior_close=r2(prev), signal_move_pct=r2((entry / prev - 1) * 100))
    if entry >= prev:  # rule: only trade after a down close
        t.update(status="DONE", state="SKIPPED", exit_reason="No dip on signal day - no trade",
                 progress_pct=100.0, return_pct=0.0, pnl_usd=0.0)
        return t, pd.Series(dtype=float)

    tgt = entry * (1 + row.target_pct / 100)
    stop = entry * (1 - row.stop_pct / 100)
    path = px.loc[entry_date:].iloc[1:int(row.hold_days)]  # days after entry; exit by day hold_days-1 after (matches backtest i+19)
    hit = path[(path >= tgt) | (path <= stop)]
    if len(hit):
        d, p = hit.index[0], float(hit.iloc[0])
        state, reason = "CLOSED", ("TARGET HIT" if p >= tgt else "STOPPED OUT")
    elif len(path) >= int(row.hold_days) - 1:
        d, p = path.index[-1], float(path.iloc[-1])
        state, reason = "CLOSED", "TIME EXIT"
    else:
        d, p = px.index[-1], float(px.iloc[-1])
        state, reason = "OPEN", None

    after = px.loc[entry_date:]
    first_day = r2((float(after.iloc[1]) / entry - 1) * 100) if len(after) > 1 else 0.0
    held = px.loc[entry_date:d]
    daily = held.pct_change().dropna()
    # measure effectiveness from entry to today: trade returns while held, 0 (cash) after exit
    window = px.loc[entry_date:].pct_change().dropna()
    daily = daily.reindex(window.index).fillna(0.0)
    ret = p / entry - 1
    progress = 100.0 if state == "CLOSED" else max(min((p - entry) / (tgt - entry) * 100, 100), -100)
    shares = row.allocation_usd / entry
    sh, so = ratios(daily)
    t.update(
        status="DONE" if state == "CLOSED" else "NOT DONE", state=state, exit_reason=reason,
        entry_date=str(entry_date.date()), entry_price=r2(entry), target_price=r2(tgt), stop_price=r2(stop),
        current_price=r2(float(px.iloc[-1])), last_price_date=str(px.index[-1].date()),
        exit_date=str(d.date()) if state == "CLOSED" else None,
        exit_price=r2(p) if state == "CLOSED" else None,
        mark_price=r2(p), return_pct=r2(ret * 100), progress_pct=r2(progress),
        distance_to_target_pct=r2((tgt / p - 1) * 100) if state == "OPEN" else 0.0,
        shares=round(shares, 4), pnl_usd=r2(shares * (p - entry)),
        sharpe_ratio=sh, sortino_ratio=so, first_day_return_pct=first_day,
        price_history=[{"date": str(i.date()), "close": r2(v)}
                       for i, v in px.loc[entry_date - pd.Timedelta(days=7):d].items()],
    )
    return t, daily * row.allocation_usd


def build(price_fn=get_prices):
    df = pd.read_csv(TRADES_CSV)
    trades, pnl_streams = [], []
    for row in df.itertuples(index=False):
        start = (pd.Timestamp(row.entry_date) - pd.Timedelta(days=14)).date().isoformat()
        t, dollar_daily = track(row, price_fn(row.symbol, start))
        trades.append(manifest_fields(t, row))
        if len(dollar_daily):
            pnl_streams.append(dollar_daily)
    port_daily = pd.Series(dtype=float)
    if pnl_streams:
        total_cap = df["allocation_usd"].sum()
        port_daily = pd.concat(pnl_streams, axis=1).fillna(0).sum(axis=1) / total_cap
    sh, so = ratios(port_daily)
    traded = [t for t in trades if t.get("state") in ("OPEN", "CLOSED")]
    customers = {}
    for t in trades:
        for c in t["customers"]:
            e = customers.setdefault(c, {"name": c, "trade_ids": [], "pnl_usd": 0.0})
            e["trade_ids"].append(t["trade_id"])
            e["pnl_usd"] = round(e["pnl_usd"] + (t.get("pnl_usd") or 0) / len(t["customers"]), 2)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "trader_first_name": TRADER_FIRST,
        "trader_last_name": TRADER_LAST,
        "timestamp": now,
        "trader": f"{TRADER_FIRST} {TRADER_LAST}",
        "system": "Kevin Hoang Earnings-Drift Trading System",
        "course": "CIS 3100 - Cal Poly Pomona",
        "updated_utc": now,
        "data_source": "Yahoo Finance daily closes",
        "summary": {
            "total_trades": len(trades),
            "done": sum(t["status"] == "DONE" for t in trades),
            "not_done": sum(t["status"] == "NOT DONE" for t in trades),
            "capital_allocated_usd": float(df["allocation_usd"].sum()),
            "capital_at_risk_usd": float(sum(t["allocation_usd"] for t in traded if t["state"] == "OPEN")),
            "realized_pnl_usd": r2(sum(t.get("pnl_usd") or 0 for t in traded if t["state"] == "CLOSED")),
            "unrealized_pnl_usd": r2(sum(t.get("pnl_usd") or 0 for t in traded if t["state"] == "OPEN")),
            "sharpe_ratio": sh, "sortino_ratio": so,
            "ratio_note": "Annualized from daily portfolio returns since first entry (0% on days in cash); risk-free rate = 0. Sortino is null when there have been no losing days (undefined).",
        },
        "customers": list(customers.values()),
        "trades": trades,
    }


if __name__ == "__main__":
    try:
        out = build()
    except Exception as e:  # keep the last good trades.json if Yahoo fails
        print("Update failed, keeping previous trades.json:", e)
        sys.exit(0)
    json.dump(out, open(OUT_JSON, "w"), indent=2)
    print(json.dumps(out["summary"], indent=2))
