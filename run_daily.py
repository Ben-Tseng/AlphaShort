from __future__ import annotations

import json

from dotenv import load_dotenv

from alphalens.config import DATA_SOURCE, SCHEMA_PATH
from alphalens.data.market_data import compute_snapshot_from_history, fetch_history
from alphalens.db import ensure_watchlist, get_conn, get_watchlist, init_db, upsert_row
from alphalens.scoring.core_scoring import compute_core_scores
from alphalens.scoring.market_timing import compute_market_timing
from alphalens.scoring.signal_engine import make_signal


def main() -> None:
    load_dotenv()
    conn = get_conn()
    init_db(conn, SCHEMA_PATH)
    ensure_watchlist(conn)

    watchlist = get_watchlist(conn)
    if not watchlist:
        print("[WARN] watchlist is empty")
        return

    for row in watchlist:
        ticker = row["ticker"]
        try:
            history = fetch_history(ticker, period="2y")
            snapshot_res = compute_snapshot_from_history(ticker, history, source=DATA_SOURCE)
            snapshot = snapshot_res.data
            date = snapshot["date"]

            upsert_row(conn, "market_snapshot", snapshot, ["ticker", "date"])

            market_outputs = compute_market_timing(snapshot)
            market_row = {
                "ticker": ticker,
                "date": date,
                "price_position_score": market_outputs.price_position_score,
                "trend_momentum_score": market_outputs.trend_momentum_score,
                "crowding_squeeze_risk_score": market_outputs.crowding_squeeze_risk_score,
                "volatility_regime_score": market_outputs.volatility_regime_score,
                "market_timing_score": market_outputs.market_timing_score,
                "allow_new_short": 1 if market_outputs.allow_new_short else 0,
                "position_size_multiplier": market_outputs.position_size_multiplier,
                "top_reasons_json": json.dumps(market_outputs.top_reasons, ensure_ascii=False),
                "debug_json": json.dumps(market_outputs.debug, ensure_ascii=False),
            }
            upsert_row(conn, "market_score", market_row, ["ticker", "date"])

            core = compute_core_scores(snapshot)
            core_row = {
                "ticker": ticker,
                "date": date,
                "ai_risk_score": core["ai_risk_score"],
                "fundamental_score": core["fundamental_score"],
                "valuation_score": core["valuation_score"],
                "final_short_score_raw": core["final_short_score_raw"],
            }
            upsert_row(conn, "core_score", core_row, ["ticker", "date"])

            signal_obj = make_signal(
                ticker=ticker,
                date=date,
                raw_score=core["final_short_score_raw"],
                market_timing_score=market_outputs.market_timing_score,
                allow_new_short=market_outputs.allow_new_short,
                position_size_multiplier=market_outputs.position_size_multiplier,
                market_reasons=market_outputs.top_reasons,
            )
            signal_row = {
                "ticker": signal_obj["ticker"],
                "date": signal_obj["date"],
                "final_short_score_raw": signal_obj["final_short_score_raw"],
                "market_timing_score": signal_obj["market_timing_score"],
                "final_score_after_timing": signal_obj["final_score_after_timing"],
                "signal_type": signal_obj["signal_type"],
                "confidence": signal_obj["confidence"],
                "allow_new_short": signal_obj["allow_new_short"],
                "position_size_multiplier": signal_obj["position_size_multiplier"],
                "rationale_json": json.dumps(signal_obj["rationale"], ensure_ascii=False),
            }
            upsert_row(conn, "signal", signal_row, ["ticker", "date"])

            conn.commit()
            print(
                f"[OK] {ticker} {date} signal={signal_obj['signal_type']} "
                f"raw={signal_obj['final_short_score_raw']:.2f} timing={signal_obj['market_timing_score']:.2f}"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] {ticker} failed: {exc}")
            conn.rollback()

    conn.close()


if __name__ == "__main__":
    main()
