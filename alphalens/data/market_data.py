from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf


@dataclass
class SnapshotResult:
    data: dict[str, Any]
    history: pd.DataFrame


def fetch_history(ticker: str, period: str = "2y") -> pd.DataFrame:
    df = yf.download(ticker, period=period, interval="1d", auto_adjust=True, progress=False)
    if df is None or df.empty:
        raise ValueError(f"No data returned for {ticker}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] for c in df.columns]
    df = df.rename(columns=str.title)
    return df


def compute_snapshot_from_history(ticker: str, history: pd.DataFrame, source: str = "yfinance") -> SnapshotResult:
    df = history.copy().dropna(subset=["Close"])
    if df.empty:
        raise ValueError(f"Close series is empty for {ticker}")

    latest = df.iloc[-1]
    close = df["Close"]
    volume = df["Volume"] if "Volume" in df.columns else pd.Series(index=df.index, dtype=float)
    last_252 = close.tail(252)

    h52 = float(last_252.max()) if not last_252.empty else float(close.max())
    l52 = float(last_252.min()) if not last_252.empty else float(close.min())

    ma50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else np.nan
    ma200 = float(close.rolling(200).mean().iloc[-1]) if len(close) >= 200 else np.nan

    r20 = float(close.pct_change(20).iloc[-1]) if len(close) > 20 else np.nan
    r1 = float(close.pct_change(1).iloc[-1]) if len(close) > 1 else np.nan

    daily_ret = close.pct_change()
    rv20 = float(daily_ret.tail(20).std() * np.sqrt(252)) if len(daily_ret.dropna()) >= 20 else np.nan

    vol = float(volume.iloc[-1]) if not volume.empty else np.nan
    vol20 = float(volume.tail(20).mean()) if len(volume.dropna()) >= 1 else np.nan

    snapshot = {
        "ticker": ticker.upper(),
        "date": df.index[-1].date().isoformat(),
        "P": float(latest["Close"]),
        "H52": h52,
        "L52": l52,
        "MA50": ma50,
        "MA200": ma200,
        "R20": r20,
        "R1": r1,
        "RV20": rv20,
        "IV30": np.nan,
        "IVpct": np.nan,
        "PCR": np.nan,
        "SI": np.nan,
        "DTC": np.nan,
        "BORROW": np.nan,
        "VOL": vol,
        "VOL20": vol20,
        "EARN_DAYS": np.nan,
        "source": source,
    }
    return SnapshotResult(data=snapshot, history=df)
