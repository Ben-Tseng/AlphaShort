from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf


@dataclass
class BacktestResult:
    stats: dict[str, float]
    trades: pd.DataFrame


def _empty_stats() -> dict[str, float]:
    return {
        "n": 0,
        "win_rate": 0.0,
        "avg_return_per_trade": 0.0,
        "max_drawdown": 0.0,
        "sharpe_like": 0.0,
        "equity_end": 1.0,
    }


def _fetch_price_map(tickers: list[str], start_date: str, end_date: str) -> dict[str, pd.Series]:
    prices: dict[str, pd.Series] = {}
    for ticker in sorted(set(tickers)):
        df = yf.download(
            ticker,
            start=start_date,
            end=end_date,
            interval="1d",
            auto_adjust=True,
            progress=False,
        )
        if df is None or df.empty:
            prices[ticker] = pd.Series(dtype=float)
            continue
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [col[0] for col in df.columns]
        prices[ticker] = df["Close"].dropna().astype(float)
    return prices


def _trade_return(entry_price: float, exit_price: float, signal_type: str, slip: float) -> tuple[float, float, float]:
    if signal_type in ("short", "strong_short"):
        entry_adj = entry_price * (1.0 - slip)
        exit_adj = exit_price * (1.0 + slip)
        ret = (entry_adj - exit_adj) / entry_adj
    else:
        entry_adj = entry_price * (1.0 + slip)
        exit_adj = exit_price * (1.0 - slip)
        ret = (exit_adj - entry_adj) / entry_adj
    return ret, entry_adj, exit_adj


def _should_revoke_position(new_signal: str, current_signal: str) -> bool:
    if current_signal in ("short", "strong_short"):
        return new_signal not in ("short", "strong_short")
    if current_signal == "long":
        return new_signal != "long"
    return False


def _simulate_trade(
    close: pd.Series,
    signal_dates: pd.DatetimeIndex,
    row: pd.Series,
    hold_days: int,
    slip: float,
    stop_loss_pct: float | None,
    take_profit_pct: float | None,
    trailing_stop_pct: float | None,
) -> dict[str, Any] | None:
    signal_date = pd.to_datetime(row["date"])
    future_idx = close.index[close.index > signal_date]
    if len(future_idx) == 0:
        return None

    entry_dt = future_idx[0]
    entry_pos = close.index.get_loc(entry_dt)
    max_exit_pos = entry_pos + hold_days
    if max_exit_pos >= len(close.index):
        return None

    scheduled_exit_dt = close.index[max_exit_pos]
    entry_price = float(close.iloc[entry_pos])
    signal_type = row["signal_type"]
    best_favorable_move = 0.0
    exit_dt = scheduled_exit_dt
    exit_price = float(close.loc[scheduled_exit_dt])
    exit_reason = "max_hold"

    revoke_dates = signal_dates[(signal_dates > signal_date) & (signal_dates <= scheduled_exit_dt)]
    revoke_map = {dt: idx for idx, dt in enumerate(revoke_dates)}

    for idx in range(entry_pos, max_exit_pos + 1):
        current_dt = close.index[idx]
        current_price = float(close.iloc[idx])
        if signal_type in ("short", "strong_short"):
            move = (entry_price - current_price) / entry_price
            loss_move = (current_price - entry_price) / entry_price
        else:
            move = (current_price - entry_price) / entry_price
            loss_move = (entry_price - current_price) / entry_price

        best_favorable_move = max(best_favorable_move, move)

        if take_profit_pct is not None and move >= take_profit_pct:
            exit_dt = current_dt
            exit_price = current_price
            exit_reason = "take_profit"
            break

        if stop_loss_pct is not None and loss_move >= stop_loss_pct:
            exit_dt = current_dt
            exit_price = current_price
            exit_reason = "stop_loss"
            break

        if trailing_stop_pct is not None and best_favorable_move > 0 and (best_favorable_move - move) >= trailing_stop_pct:
            exit_dt = current_dt
            exit_price = current_price
            exit_reason = "trailing_stop"
            break

        if current_dt in revoke_map:
            exit_dt = current_dt
            exit_price = current_price
            exit_reason = "signal_revoked"
            break

    ret, entry_adj, exit_adj = _trade_return(entry_price, exit_price, signal_type, slip)
    return {
        "ticker": row["ticker"],
        "signal_date": signal_date.date().isoformat(),
        "entry_date": entry_dt.date().isoformat(),
        "exit_date": exit_dt.date().isoformat(),
        "signal_type": signal_type,
        "entry": entry_price,
        "exit": exit_price,
        "entry_adj": entry_adj,
        "exit_adj": exit_adj,
        "return": ret,
        "exit_reason": exit_reason,
        "raw_score": row.get("final_short_score_raw"),
        "timing_score": row.get("market_timing_score"),
    }


def run_backtest(
    signal_df: pd.DataFrame,
    hold_days: int,
    slippage_bp: int,
    stop_loss_pct: float | None = 0.10,
    take_profit_pct: float | None = 0.15,
    trailing_stop_pct: float | None = 0.08,
) -> BacktestResult:
    if signal_df.empty:
        return BacktestResult(stats=_empty_stats(), trades=pd.DataFrame())

    signal_df = signal_df.copy()
    signal_df["date"] = pd.to_datetime(signal_df["date"])
    signal_df = signal_df.sort_values(["ticker", "date"]).reset_index(drop=True)

    trade_candidates = signal_df[signal_df["signal_type"].isin(["short", "strong_short", "long"])].copy()
    if trade_candidates.empty:
        return BacktestResult(stats=_empty_stats(), trades=pd.DataFrame())

    tickers = trade_candidates["ticker"].unique().tolist()
    start = (trade_candidates["date"].min() - pd.Timedelta(days=20)).date().isoformat()
    end = (trade_candidates["date"].max() + pd.Timedelta(days=hold_days + 20)).date().isoformat()
    price_map = _fetch_price_map(tickers, start, end)

    signal_map = {
        ticker: group[["date", "signal_type"]].reset_index(drop=True)
        for ticker, group in signal_df.groupby("ticker", sort=False)
    }

    slip = slippage_bp / 10000.0
    trades: list[dict[str, Any]] = []

    for _, row in trade_candidates.iterrows():
        ticker = row["ticker"]
        close = price_map.get(ticker, pd.Series(dtype=float))
        if close.empty:
            continue

        later_signals = signal_map[ticker]
        later_signals = later_signals[later_signals["date"] > pd.to_datetime(row["date"])]
        revoke_dates = later_signals[
            later_signals["signal_type"].apply(lambda x: _should_revoke_position(str(x), str(row["signal_type"])))
        ]["date"]

        trade = _simulate_trade(
            close=close,
            signal_dates=pd.DatetimeIndex(revoke_dates),
            row=row,
            hold_days=hold_days,
            slip=slip,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            trailing_stop_pct=trailing_stop_pct,
        )
        if trade is not None:
            trades.append(trade)

    trade_df = pd.DataFrame(trades)
    if trade_df.empty:
        return BacktestResult(stats=_empty_stats(), trades=trade_df)

    returns = trade_df["return"].astype(float)
    equity_curve = (1.0 + returns).cumprod()
    rolling_peak = equity_curve.cummax()
    drawdown = equity_curve / rolling_peak - 1.0

    std = float(returns.std(ddof=0))
    sharpe_like = 0.0 if std == 0 else float(returns.mean() / std * np.sqrt(252 / max(hold_days, 1)))

    stats = {
        "n": int(len(returns)),
        "win_rate": float((returns > 0).mean()),
        "avg_return_per_trade": float(returns.mean()),
        "max_drawdown": float(drawdown.min()),
        "sharpe_like": sharpe_like,
        "equity_end": float(equity_curve.iloc[-1]),
    }
    return BacktestResult(stats=stats, trades=trade_df)
