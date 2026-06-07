from __future__ import annotations

from typing import Any


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def compute_core_scores(snapshot: dict[str, Any]) -> dict[str, float]:
    ai_risk_score = 70.0
    valuation_score = 60.0

    r20 = snapshot.get("R20")
    if r20 is None or r20 != r20:
        fundamental_score = 50.0
    else:
        fundamental_score = clamp(50.0 + (-float(r20)) * 200.0, 0.0, 100.0)

    final_short_score_raw = (
        0.45 * ai_risk_score + 0.35 * fundamental_score + 0.20 * valuation_score
    )

    return {
        "ai_risk_score": ai_risk_score,
        "fundamental_score": fundamental_score,
        "valuation_score": valuation_score,
        "final_short_score_raw": final_short_score_raw,
    }
