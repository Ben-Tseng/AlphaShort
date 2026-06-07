from __future__ import annotations

from dataclasses import dataclass
from typing import Any


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def lin100(x: float, low: float, high: float) -> float:
    if high == low:
        return 0.0
    return clamp((x - low) / (high - low) * 100.0, 0.0, 100.0)


def weighted_average(parts: list[tuple[float, float | None]]) -> float | None:
    valid = [(w, v) for w, v in parts if v is not None]
    if not valid:
        return None
    total_w = sum(w for w, _ in valid)
    if total_w <= 0:
        return None
    return sum(w * v for w, v in valid) / total_w


def _get(inputs: dict[str, Any], key: str) -> float | None:
    val = inputs.get(key)
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if f != f:
        return None
    return f


@dataclass
class MarketOutputs:
    price_position_score: float
    trend_momentum_score: float
    crowding_squeeze_risk_score: float
    volatility_regime_score: float
    market_timing_score: float
    allow_new_short: bool
    position_size_multiplier: float
    top_reasons: list[str]
    debug: dict[str, Any]


def compute_market_timing(inputs: dict[str, Any]) -> MarketOutputs:
    p = _get(inputs, "P")
    h52 = _get(inputs, "H52")
    l52 = _get(inputs, "L52")
    ma50 = _get(inputs, "MA50")
    ma200 = _get(inputs, "MA200")
    r20 = _get(inputs, "R20")
    r1 = _get(inputs, "R1")
    rv20 = _get(inputs, "RV20")
    iv30 = _get(inputs, "IV30")
    ivpct = _get(inputs, "IVpct")
    pcr = _get(inputs, "PCR")
    si = _get(inputs, "SI")
    dtc = _get(inputs, "DTC")
    borrow = _get(inputs, "BORROW")
    vol = _get(inputs, "VOL")
    vol20 = _get(inputs, "VOL20")
    earn_days = _get(inputs, "EARN_DAYS")

    if p is not None and h52 is not None and l52 is not None and (h52 - l52) > 0:
        pos52 = clamp((p - l52) / (h52 - l52), 0.0, 1.0)
    else:
        pos52 = 0.55

    price_pos1 = clamp(100.0 - 200.0 * abs(pos52 - 0.55), 0.0, 100.0)

    if p is not None and h52 is not None and h52 > 0:
        dd = 1.0 - p / h52
    else:
        dd = 0.0

    price_pos2 = 100.0 - lin100(dd, 0.15, 0.50)
    price_position = 0.6 * price_pos1 + 0.4 * price_pos2

    ma_trend = 0.0
    if p is not None and ma50 is not None and p < ma50:
        ma_trend += 50.0
    if ma50 is not None and ma200 is not None and ma50 < ma200:
        ma_trend += 50.0

    mom20 = lin100(-r20, 0.0, 0.15) if r20 is not None else None

    vol_ratio = None
    if vol is not None and vol20 is not None and vol20 > 0:
        vol_ratio = vol / vol20

    vol_confirm = None
    if r1 is not None and r1 < 0 and vol_ratio is not None:
        vol_confirm = lin100(vol_ratio, 1.0, 2.5)

    trend_momentum = weighted_average(
        [(0.45, ma_trend), (0.40, mom20), (0.15, vol_confirm)]
    )
    trend_momentum = 50.0 if trend_momentum is None else trend_momentum

    si_score = lin100(si, 0.08, 0.25) if si is not None else None
    dtc_score = lin100(dtc, 2.0, 8.0) if dtc is not None else None
    pcr_score = lin100(pcr, 0.9, 1.6) if pcr is not None else None
    borrow_score = lin100(borrow, 0.02, 0.15) if borrow is not None else None

    crowding_base = weighted_average(
        [(0.35, si_score), (0.30, dtc_score), (0.20, pcr_score), (0.15, borrow_score)]
    )
    crowding_base = 50.0 if crowding_base is None else crowding_base

    squeeze_bonus = 0.0
    if r1 is not None and r1 > 0.05 and vol_ratio is not None and vol_ratio > 2.0:
        squeeze_bonus = 15.0

    crowding = clamp(crowding_base + squeeze_bonus, 0.0, 100.0)

    iv_score = 100.0 - lin100(ivpct, 0.60, 0.95) if ivpct is not None else None

    ivrv = 1.2
    if iv30 is not None and rv20 is not None and rv20 > 0:
        ivrv = iv30 / rv20
    ivrv_score = 100.0 - lin100(ivrv, 1.1, 1.8)

    vol_regime = weighted_average([(0.55, iv_score), (0.45, ivrv_score)])
    vol_regime = 60.0 if vol_regime is None else vol_regime

    earnings_penalty = 40.0 if earn_days is not None and earn_days <= 3 else 0.0
    vol_regime = clamp(vol_regime - earnings_penalty, 0.0, 100.0)

    allow_new_short = True
    if dd > 0.55 and si is not None and si > 0.20:
        allow_new_short = False
    if ivpct is not None and ivpct > 0.95:
        allow_new_short = False
    if earn_days is not None and earn_days <= 1:
        allow_new_short = False
    if r1 is not None and r1 > 0.08 and vol_ratio is not None and vol_ratio > 2.5 and dtc is not None and dtc > 5:
        allow_new_short = False

    position_size_multiplier = 1.0
    if (si is not None and si > 0.15) or (dtc is not None and dtc > 5):
        position_size_multiplier *= 0.6
    if ivpct is not None and ivpct > 0.85:
        position_size_multiplier *= 0.7
    if dd > 0.45:
        position_size_multiplier *= 0.7
    position_size_multiplier = clamp(position_size_multiplier, 0.2, 1.0)

    market = (
        0.30 * price_position
        + 0.30 * trend_momentum
        + 0.25 * (100.0 - crowding)
        + 0.15 * vol_regime
    )

    top_reasons: list[str] = [
        f"PricePosition={price_position:.1f}",
        f"TrendMomentum={trend_momentum:.1f}",
        f"CrowdingRisk={crowding:.1f}",
        f"VolRegime={vol_regime:.1f}",
    ]
    if not allow_new_short:
        top_reasons.append("HardBlock=ON")
    if position_size_multiplier < 1.0:
        top_reasons.append(f"SizeMultiplier={position_size_multiplier:.2f}")

    debug = {
        "pos52": pos52,
        "dd": dd,
        "price_pos1": price_pos1,
        "price_pos2": price_pos2,
        "ma_trend": ma_trend,
        "mom20": mom20,
        "vol_ratio": vol_ratio,
        "vol_confirm": vol_confirm,
        "si_score": si_score,
        "dtc_score": dtc_score,
        "pcr_score": pcr_score,
        "borrow_score": borrow_score,
        "crowding_base": crowding_base,
        "squeeze_bonus": squeeze_bonus,
        "iv_score": iv_score,
        "ivrv": ivrv,
        "ivrv_score": ivrv_score,
        "earnings_penalty": earnings_penalty,
    }

    return MarketOutputs(
        price_position_score=clamp(price_position, 0.0, 100.0),
        trend_momentum_score=clamp(trend_momentum, 0.0, 100.0),
        crowding_squeeze_risk_score=clamp(crowding, 0.0, 100.0),
        volatility_regime_score=clamp(vol_regime, 0.0, 100.0),
        market_timing_score=clamp(market, 0.0, 100.0),
        allow_new_short=allow_new_short,
        position_size_multiplier=position_size_multiplier,
        top_reasons=top_reasons,
        debug=debug,
    )
