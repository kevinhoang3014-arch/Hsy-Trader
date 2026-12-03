# Kevin Hoang – CIS 3100 Trading System

Tracks trades from my equity research against real Yahoo Finance prices and publishes them as a public JSON web service.

- **Dashboard:** `index.html`: each trade shows DONE / NOT DONE, % progress to target, entry/target/stop, P&L, Sharpe/Sortino and a price chart.
- **Web service:** `trades.json`: trades, customers/investors, P&L, Sharpe and Sortino ratios, for ERP and CRM systems.
- **Trades input:** `trades.csv`: one row per designed trade.
- **Price polling:** `update.py`, run automatically by GitHub Actions 3 times every trading day.

## Trade 1: HSY Q3 earnings dip (from my research notebook)
Buy HSY at the Oct 29, 2026 close only if it closed down on earnings day. Target +3%, stop −3%, time exit after 20 trading days.
Backtest: 9 of 10 dip years won, avg +3.3%, p = 0.011.

## Add a trade
Add a row to `trades.csv` (customers separated by `;`), commit it, then go to **Actions → Update trades.json → Run workflow**.
