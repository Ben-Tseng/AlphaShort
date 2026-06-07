from __future__ import annotations

from typing import Any


def make_signal(
    ticker: str,
    date: str,
    raw_score: float,
    market_timing_score: float,
    allow_new_short: bool,
    position_size_multiplier: float,
    market_reasons: list[str],
) -> dict[str, Any]:
    final_score_after_timing = raw_score * (0.6 + 0.4 * market_timing_score / 100.0)

    if raw_score >= 75 and allow_new_short and market_timing_score >= 55:
        signal_type = "strong_short"
        confidence = 0.75
    elif raw_score >= 65 and allow_new_short:
        signal_type = "short"
        confidence = 0.62
    elif raw_score <= 30:
        signal_type = "long"
        confidence = 0.60
    else:
        signal_type = "observe"
        confidence = 0.50

    rationale = {
        "market_reasons": market_reasons,
        "key_numbers": {
            "raw": raw_score,
            "timing": market_timing_score,
            "mult": position_size_multiplier,
            "allow": allow_new_short,
        },
    }

    return {
        "ticker": ticker,
        "date": date,
        "final_short_score_raw": raw_score,
        "market_timing_score": market_timing_score,
        "final_score_after_timing": final_score_after_timing,
        "signal_type": signal_type,
        "confidence": confidence,
        "allow_new_short": 1 if allow_new_short else 0,
        "position_size_multiplier": position_size_multiplier,
        "rationale": rationale,
    }
