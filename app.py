from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from alphalens.backtest.backtester import run_backtest
from alphalens.config import SCHEMA_PATH
from alphalens.db import (
    add_watchlist_ticker,
    ensure_watchlist,
    get_conn,
    get_watchlist,
    init_db,
    remove_watchlist_ticker,
)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_json_list(raw: object) -> list[str]:
    if not isinstance(raw, str) or not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def compute_trade_quality(trades: pd.DataFrame, fallback_confidence: float, signal_type: str) -> tuple[float, float, float, int]:
    if trades.empty:
        base_win = 0.60 if signal_type == "strong_short" else 0.55
        win_rate = (base_win + fallback_confidence) / 2.0
        payoff_ratio = 1.30 if signal_type == "strong_short" else 1.10
        avg_win = 0.05
        avg_loss = 0.04
        expected_return = win_rate * avg_win - (1.0 - win_rate) * avg_loss
        return win_rate, payoff_ratio, expected_return, 0

    returns = trades["return"].astype(float)
    wins = returns[returns > 0]
    losses = returns[returns <= 0]
    sample_n = int(len(returns))

    observed_win_rate = float((returns > 0).mean())
    # Small sample smoothing to prevent one or two historical trades dominating the forecast.
    prior_strength = 6.0
    smoothed_win_rate = ((observed_win_rate * sample_n) + (fallback_confidence * prior_strength)) / (sample_n + prior_strength)

    avg_win = float(wins.mean()) if not wins.empty else 0.0
    avg_loss = abs(float(losses.mean())) if not losses.empty else 0.0
    if avg_loss > 0:
        payoff_ratio = avg_win / avg_loss
    else:
        payoff_ratio = 2.0 if avg_win > 0 else 1.0

    expected_return = smoothed_win_rate * avg_win - (1.0 - smoothed_win_rate) * avg_loss
    return smoothed_win_rate, payoff_ratio, expected_return, sample_n


def estimate_position(signal_type: str, confidence: float, multiplier: float, actionable: bool) -> float:
    if not actionable:
        return 0.0
    base_map = {
        "strong_short": 0.18,
        "short": 0.10,
        "long": 0.08,
        "observe": 0.00,
    }
    base = base_map.get(signal_type, 0.00)
    if base == 0:
        return 0.0
    scaled = base * (confidence / 0.75) * multiplier
    return clamp(scaled, 0.02, 0.25)


def derive_risk_levels(rv20: float | None, hold_days: int, payoff_ratio: float) -> tuple[float, float, float]:
    if rv20 is None or rv20 != rv20:
        stop_loss_pct = 0.08
    else:
        horizon_vol = float(rv20) * (hold_days / 252.0) ** 0.5
        stop_loss_pct = clamp(horizon_vol * 0.7, 0.05, 0.16)
    trailing_stop_pct = clamp(stop_loss_pct * 0.75, 0.04, 0.12)
    take_profit_pct = clamp(stop_loss_pct * max(payoff_ratio, 1.1), 0.08, 0.30)
    return stop_loss_pct, take_profit_pct, trailing_stop_pct


def build_strategy(signal_type: str, hold_days: int, stop_loss_pct: float, take_profit_pct: float, trailing_stop_pct: float) -> str:
    if signal_type == "observe":
        return "观望：暂不入场，等待下一批次信号重新转强。"
    if signal_type in ("short", "strong_short"):
        return (
            f"做空策略：信号日次日收盘近似入场；最多持有 {hold_days} 个交易日；"
            f"止损 +{stop_loss_pct:.1%}，止盈 -{take_profit_pct:.1%}，移动止损 {trailing_stop_pct:.1%}；"
            "若后续信号降级为 observe/long，则提前离场。"
        )
    return (
        f"做多策略：信号日次日收盘近似入场；最多持有 {hold_days} 个交易日；"
        f"止损 -{stop_loss_pct:.1%}，止盈 +{take_profit_pct:.1%}，移动止损 {trailing_stop_pct:.1%}；"
        "若后续信号撤销，则提前离场。"
    )


def evaluate_actionability(row: pd.Series, previous_row: pd.Series | None) -> tuple[bool, str, list[str]]:
    reasons: list[str] = []
    signal_type = str(row["signal_type"])
    if signal_type not in ("short", "strong_short"):
        reasons.append(f"最新信号已不是做空，当前为 {signal_type}")

    if int(row.get("allow_new_short", 0)) != 1:
        reasons.append("风控禁止开新空单")

    raw_score = float(row.get("final_short_score_raw") or 0.0)
    if raw_score < 65:
        reasons.append(f"原始空头分数偏低 ({raw_score:.1f} < 65)")

    timing_score = float(row.get("market_timing_score") or 0.0)
    if timing_score < 60:
        reasons.append(f"市场时机不足 ({timing_score:.1f} < 60)")

    r1 = row.get("R1")
    if pd.notna(r1) and float(r1) > 0:
        reasons.append(f"最近 1 日价格反弹 ({float(r1):.1%})")

    p = row.get("P")
    ma50 = row.get("MA50")
    if pd.notna(p) and pd.notna(ma50) and float(p) > float(ma50):
        reasons.append("价格重新站上 MA50")

    if previous_row is not None:
        prev_signal = str(previous_row["signal_type"])
        if prev_signal in ("short", "strong_short") and signal_type == "observe":
            reasons.append(f"相较上一期 {prev_signal}，本期已撤销做空观点")

    actionable = len(reasons) == 0
    status = "可执行做空" if actionable else "仅观察"
    return actionable, status, reasons


def build_recommendations(conn, hold_days: int, slippage_bp: int) -> pd.DataFrame:
    latest_sql = """
    WITH ranked AS (
      SELECT
        s.ticker,
        s.date,
        s.signal_type,
        s.confidence,
        s.final_short_score_raw,
        s.market_timing_score,
        s.final_score_after_timing,
        s.allow_new_short,
        s.position_size_multiplier,
        ms.P,
        ms.MA50,
        ms.R1,
        ms.RV20,
        m.top_reasons_json,
        ROW_NUMBER() OVER (PARTITION BY s.ticker ORDER BY s.date DESC) AS rn
      FROM signal s
      LEFT JOIN market_snapshot ms ON s.ticker=ms.ticker AND s.date=ms.date
      LEFT JOIN market_score m ON s.ticker=m.ticker AND s.date=m.date
    )
    SELECT * FROM ranked WHERE rn <= 2
    ORDER BY ticker, date DESC
    """
    latest = pd.read_sql_query(latest_sql, conn)
    if latest.empty:
        return pd.DataFrame()

    recs: list[dict[str, object]] = []
    for ticker, group in latest.groupby("ticker", sort=False):
        current_row = group.iloc[0]
        previous_row = group.iloc[1] if len(group) > 1 else None
        signal_type = str(current_row["signal_type"])
        confidence = float(current_row["confidence"])
        multiplier = float(current_row["position_size_multiplier"])

        actionable, status, invalidation_reasons = evaluate_actionability(current_row, previous_row)

        hist_sql = """
        SELECT ticker, date, signal_type, final_short_score_raw, market_timing_score
        FROM signal
        WHERE ticker=?
        ORDER BY date ASC
        """
        sig_df = pd.read_sql_query(hist_sql, conn, params=[ticker])
        stop_loss_pct, take_profit_pct, trailing_stop_pct = derive_risk_levels(current_row.get("RV20"), hold_days, 1.2)
        bt_result = run_backtest(
            sig_df,
            hold_days=hold_days,
            slippage_bp=slippage_bp,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            trailing_stop_pct=trailing_stop_pct,
        )
        directional_trades = bt_result.trades
        if directional_trades.empty or "signal_type" not in directional_trades.columns:
            directional_trades = pd.DataFrame(columns=["signal_type", "return"])
        else:
            directional_trades = directional_trades[directional_trades["signal_type"] == signal_type]

        win_rate, payoff_ratio, expected_return, sample_n = compute_trade_quality(
            directional_trades,
            fallback_confidence=confidence,
            signal_type=signal_type,
        )

        stop_loss_pct, take_profit_pct, trailing_stop_pct = derive_risk_levels(
            current_row.get("RV20"),
            hold_days,
            payoff_ratio,
        )
        position = estimate_position(signal_type, confidence, multiplier, actionable)
        strategy = build_strategy(signal_type, hold_days, stop_loss_pct, take_profit_pct, trailing_stop_pct)
        top_reasons = " | ".join(parse_json_list(current_row.get("top_reasons_json")))
        invalidation_text = " | ".join(invalidation_reasons)

        recs.append(
            {
                "ticker": ticker,
                "date": current_row["date"],
                "current_price": current_row.get("P"),
                "signal_type": signal_type,
                "status": status,
                "胜率(预测)": win_rate,
                "盈亏比(预测)": payoff_ratio,
                "预期收益/笔": expected_return,
                "建议仓位": position,
                "样本交易数": sample_n,
                "策略": strategy,
                "信号依据": top_reasons,
                "撤销/失效原因": invalidation_text,
            }
        )

    rec_df = pd.DataFrame(recs)
    if rec_df.empty:
        return rec_df

    rank_map = {"可执行做空": 2, "仅观察": 1}
    rec_df["_rank"] = rec_df["status"].map(rank_map).fillna(0)
    rec_df = rec_df.sort_values(["_rank", "胜率(预测)", "预期收益/笔"], ascending=[False, False, False]).drop(columns=["_rank"])
    return rec_df


load_dotenv()

st.set_page_config(page_title="AlphaLens MVP", layout="wide")
st.title("AlphaLens MVP")

conn = get_conn()
init_db(conn, SCHEMA_PATH)
ensure_watchlist(conn)

with st.sidebar:
    st.header("Watchlist")

    with st.form("add_ticker_form", clear_on_submit=True):
        new_ticker = st.text_input("Add ticker", placeholder="例如: AAPL")
        tag = st.text_input("Tag", value="manual")
        add_submit = st.form_submit_button("Add")
        if add_submit and new_ticker.strip():
            add_watchlist_ticker(conn, new_ticker, tag=tag.strip() or "manual")
            st.rerun()

    watch_rows = get_watchlist(conn)
    watch_df = pd.DataFrame([dict(row) for row in watch_rows])
    if not watch_df.empty:
        to_remove = st.selectbox("Remove ticker", ["-"] + watch_df["ticker"].tolist())
        if st.button("Remove") and to_remove != "-":
            remove_watchlist_ticker(conn, to_remove)
            st.rerun()
        st.dataframe(watch_df, use_container_width=True, hide_index=True)
    else:
        st.info("Watchlist is empty")

    page = st.radio("Page", ["Dashboard", "Ticker Detail", "Backtest"])

if page == "Dashboard":
    st.subheader("Latest Signals")
    signal_sql = """
    SELECT
      s.date,
      s.ticker,
      s.signal_type,
      s.confidence,
      s.final_short_score_raw,
      s.market_timing_score,
      s.final_score_after_timing,
      s.allow_new_short,
      s.position_size_multiplier
    FROM signal s
    ORDER BY s.date DESC, s.final_score_after_timing DESC
    LIMIT 500
    """
    signal_df = pd.read_sql_query(signal_sql, conn)
    if signal_df.empty:
        st.warning("No signals yet. Please run: python run_daily.py")
    else:
        st.dataframe(signal_df, use_container_width=True, hide_index=True)

        st.markdown("### 投资建议（带风控）")
        rc1, rc2 = st.columns(2)
        rec_hold_days = rc1.slider("建议-持有天数", 30, 252, 90)
        rec_slippage = rc2.slider("建议-滑点 (bp)", 0, 50, 10)

        if st.button("生成投资建议"):
            st.session_state["recommendation_df"] = build_recommendations(
                conn,
                hold_days=rec_hold_days,
                slippage_bp=rec_slippage,
            )

        recommendation_df = st.session_state.get("recommendation_df")
        if recommendation_df is not None:
            if recommendation_df.empty:
                st.info("暂无可生成建议的数据。")
            else:
                show_df = recommendation_df.copy()
                show_df["胜率(预测)"] = show_df["胜率(预测)"].map(lambda x: f"{x:.1%}")
                show_df["盈亏比(预测)"] = show_df["盈亏比(预测)"].map(lambda x: f"{x:.2f}")
                show_df["预期收益/笔"] = show_df["预期收益/笔"].map(lambda x: f"{x:.2%}")
                show_df["建议仓位"] = show_df["建议仓位"].map(lambda x: f"{x:.1%}")
                st.dataframe(show_df, use_container_width=True, hide_index=True)
                st.caption("说明：只有 status=可执行做空 时，系统才建议开仓；其余均视为观察名单。")

elif page == "Ticker Detail":
    st.subheader("Ticker Detail")
    tickers = [row["ticker"] for row in get_watchlist(conn)]
    if not tickers:
        st.warning("Watchlist is empty")
    else:
        ticker = st.selectbox("Ticker", tickers)
        detail_sql = """
        SELECT
          s.date,
          s.ticker,
          s.signal_type,
          s.confidence,
          s.final_short_score_raw,
          s.market_timing_score,
          s.final_score_after_timing,
          m.price_position_score,
          m.trend_momentum_score,
          m.crowding_squeeze_risk_score,
          m.volatility_regime_score,
          m.top_reasons_json,
          c.ai_risk_score,
          c.fundamental_score,
          c.valuation_score
        FROM signal s
        LEFT JOIN market_score m ON s.ticker=m.ticker AND s.date=m.date
        LEFT JOIN core_score c ON s.ticker=c.ticker AND s.date=c.date
        WHERE s.ticker=?
        ORDER BY s.date DESC
        LIMIT 60
        """
        detail_df = pd.read_sql_query(detail_sql, conn, params=[ticker])
        if detail_df.empty:
            st.info("No rows for this ticker yet")
        else:
            detail_df["top_reasons"] = detail_df["top_reasons_json"].apply(lambda x: " | ".join(parse_json_list(x)))
            detail_df = detail_df.drop(columns=["top_reasons_json"])
            st.dataframe(detail_df, use_container_width=True, hide_index=True)

else:
    st.subheader("Backtest")
    c1, c2, c3 = st.columns(3)
    hold_days = c1.slider("Hold days", 30, 252, 90)
    slippage_bp = c2.slider("Slippage (bp)", 0, 50, 10)
    use_last_n = c3.number_input("Use last N signal rows", min_value=10, max_value=5000, value=300, step=10)

    r1, r2, r3 = st.columns(3)
    stop_loss_pct = r1.slider("Stop loss %", 3, 20, 10) / 100.0
    take_profit_pct = r2.slider("Take profit %", 5, 35, 15) / 100.0
    trailing_stop_pct = r3.slider("Trailing stop %", 3, 20, 8) / 100.0

    if st.button("Run Backtest"):
        backtest_sql = """
        SELECT
          ticker,
          date,
          signal_type,
          final_short_score_raw,
          market_timing_score
        FROM signal
        ORDER BY date DESC
        LIMIT ?
        """
        backtest_df = pd.read_sql_query(backtest_sql, conn, params=[int(use_last_n)])
        if backtest_df.empty:
            st.warning("No signal data for backtest.")
        else:
            backtest_df = backtest_df.sort_values("date")
            result = run_backtest(
                backtest_df,
                hold_days=hold_days,
                slippage_bp=slippage_bp,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                trailing_stop_pct=trailing_stop_pct,
            )
            stats = result.stats

            m1, m2, m3 = st.columns(3)
            m4, m5, m6 = st.columns(3)
            m1.metric("n", int(stats["n"]))
            m2.metric("win_rate", f"{stats['win_rate']:.2%}")
            m3.metric("avg_return_per_trade", f"{stats['avg_return_per_trade']:.2%}")
            m4.metric("max_drawdown", f"{stats['max_drawdown']:.2%}")
            m5.metric("sharpe_like", f"{stats['sharpe_like']:.2f}")
            m6.metric("equity_end", f"{stats['equity_end']:.3f}")

            st.markdown("### Exit Breakdown")
            if result.trades.empty:
                st.info("No executable trades generated under current rules.")
            else:
                exit_summary = (
                    result.trades.groupby("exit_reason").size().reset_index(name="count").sort_values("count", ascending=False)
                )
                st.dataframe(exit_summary, use_container_width=True, hide_index=True)

                st.markdown("### Trades")
                show_cols = [
                    "ticker",
                    "signal_date",
                    "entry_date",
                    "exit_date",
                    "signal_type",
                    "entry",
                    "exit",
                    "return",
                    "exit_reason",
                    "raw_score",
                    "timing_score",
                ]
                st.dataframe(result.trades[show_cols], use_container_width=True, hide_index=True)

conn.close()
