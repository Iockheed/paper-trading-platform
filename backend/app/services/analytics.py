"""Read-side analytics for the dashboard. Every number is derived from persisted simulation data."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np

from app.core.timeutil import ts_to_iso
from app.db.repositories import Repository, TransactionFilters
from app.engine.metrics import downsample, equity_metrics, trade_metrics
from app.engine.models import MANUAL_STRATEGY
from app.engine.simulator import LiveSimulator
from app.strategies.registry import STRATEGIES


class AnalyticsService:
    def __init__(self, repo: Repository, simulator: LiveSimulator) -> None:
        self.repo = repo
        self.simulator = simulator

    def _equity_arrays(self) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]]]:
        rows = self.repo.list_equity()
        ts = np.array([r["ts"] for r in rows], dtype=np.int64)
        equity = np.array([r["equity"] for r in rows], dtype=float)
        return ts, equity, rows

    def overview(self) -> dict[str, Any]:
        account = self.simulator.account_snapshot()
        trades = self.repo.all_trades()
        tm = trade_metrics(trades)
        ts, equity, _ = self._equity_arrays()
        em = equity_metrics(ts, equity, account["initial_balance"])
        current_dd = 0.0
        if account["peak_equity"] > 0:
            current_dd = max(0.0, (account["peak_equity"] - account["equity"]) / account["peak_equity"] * 100)
        recent = self.repo.list_transactions(TransactionFilters(), limit=10)
        return {
            "account": {k: v for k, v in account.items() if k not in ("positions", "pending_orders", "prices")},
            "performance": {
                "closed_trades": tm["trades"],
                "wins": tm["wins"],
                "losses": tm["losses"],
                "win_rate_pct": tm["win_rate_pct"],
                "profit_factor": tm["profit_factor"],
                "profit_factor_infinite": tm["profit_factor_infinite"],
                "avg_trade": tm["avg_trade"],
                "max_drawdown_pct": em["max_drawdown_pct"],
                "current_drawdown_pct": round(current_dd, 4),
                "sharpe": em["sharpe"],
                "total_return_pct": account["total_return_pct"],
                "snapshots": em["bars"],
            },
            "positions": account["positions"],
            "pending_orders_count": len(account["pending_orders"]),
            "simulation": self.simulator.status_dict(),
            "recent_transactions": recent,
        }

    def equity_curve(self, max_points: int = 1500) -> list[dict[str, Any]]:
        _, _, rows = self._equity_arrays()
        points = [
            {
                "time": r["ts"],
                "equity": round(r["equity"], 2),
                "cash": round(r["cash"], 2),
                "drawdown": round(r["drawdown_pct"], 3),
                "realized_pnl": round(r["realized_pnl"], 2),
                "unrealized_pnl": round(r["unrealized_pnl"], 2),
            }
            for r in rows
        ]
        return downsample(points, max_points)

    def strategy_performance(self) -> list[dict[str, Any]]:
        trades = self.repo.all_trades()
        by_strategy: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for trade in trades:
            by_strategy[trade["strategy"]].append(trade)
        signal_counts = self.repo.signal_counts_by_strategy()
        account = self.simulator.account_snapshot()
        open_positions: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for pos in account["positions"]:
            open_positions[pos["strategy"]].append(pos)

        keys = list(STRATEGIES) + [MANUAL_STRATEGY]
        result = []
        for key in keys:
            name = STRATEGIES[key].name if key in STRATEGIES else "Manual orders"
            stats = trade_metrics(by_strategy.get(key, []))
            positions = open_positions.get(key, [])
            counts = signal_counts.get(key, {})
            unrealized = round(sum(p["unrealized_pnl"] for p in positions), 2)
            result.append(
                {
                    "key": key,
                    "name": name,
                    **stats,
                    "open_positions": len(positions),
                    "unrealized_pnl": unrealized,
                    "total_pnl": round((stats["net_pnl"] or 0.0) + unrealized, 2),
                    "signals_total": int(sum(counts.values())),
                    "signals_order_created": counts.get("order_created", 0),
                    "signals_rejected": counts.get("rejected", 0),
                    "signals_ignored": counts.get("ignored", 0),
                    "last_trade_exit": ts_to_iso(max((t["exit_ts"] for t in by_strategy.get(key, [])), default=None)),
                }
            )
        return result
