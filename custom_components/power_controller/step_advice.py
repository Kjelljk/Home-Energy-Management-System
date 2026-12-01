"""Is the next capacity step worth it? (2.19.0, owner's item #21)

Once a day the planner also plans the next 72 h with the next capacity step as the limit. The two
plans are compared:

* **Energy cost** of the controlled devices over the horizon (all-in price incl. VAT). Energy a plan
  cannot deliver (an EV that does not reach its target) still has to be bought later, so it is
  added at the horizon's average price – otherwise "charging less" would look like a saving.
* **Saving per day** = the difference spread over the horizon's days. The last 7 daily values are
  averaged and multiplied by the days left in the month.
* **Extra cost** of the step = the difference in the monthly capacity charge. The capacity charge
  is for the whole month, so accepting a higher step costs the full difference however late in the
  month it is.
* **Comfort / EV**: kWh an EV would miss and degree-hours a room would be too cold, with each step.

Verdict: ``worth_it`` (the saving for the rest of the month is larger than the extra cost),
``comfort`` (it does not pay, but the higher step gives the EV / rooms what they need),
``not_worth``, ``not_limiting`` (the plans are the same – the step does not hold anything back),
``no_next_step``.
"""
from __future__ import annotations

HISTORY = 7
EV_UNMET_MIN_KWH = 1.0
ZONE_UNMET_MIN_CH = 1.0


def plan_cost(plans: dict[str, list], prices: list[float], dt: float) -> float:
    """NOK for the planned energy of all devices (kW per slot × price per kWh × slot hours)."""
    total = 0.0
    for series in plans.values():
        for t, kw in enumerate(series or []):
            if kw and t < len(prices) and prices[t] is not None:
                total += float(kw) * float(prices[t]) * dt
    return total


def split_unmet(unmet: dict[str, float]) -> tuple[float, float]:
    """(EV kWh missing, room °C·h too cold)."""
    ev = sum(float(v or 0) for k, v in unmet.items() if not str(k).startswith("zone:"))
    zone = sum(float(v or 0) for k, v in unmet.items() if str(k).startswith("zone:"))
    return ev, zone


def evaluate(
    current_kw: float, next_kw: float | None, current_fee: float, next_fee: float,
    cost_now: float, cost_next: float, unmet_now: dict[str, float], unmet_next: dict[str, float],
    avg_price: float, horizon_h: float, days_left: float, history: list[float],
) -> dict:
    """The comparison as a dict for the panel / notification. ``history`` is updated in place
    (last HISTORY daily savings)."""
    if not next_kw:
        return {"verdict": "no_next_step", "current_kw": current_kw}
    ev_a, zone_a = split_unmet(unmet_now)
    ev_b, zone_b = split_unmet(unmet_next)
    adj_a = cost_now + ev_a * avg_price
    adj_b = cost_next + ev_b * avg_price
    per_day = (adj_a - adj_b) * 24.0 / max(1.0, horizon_h)
    history.append(round(per_day, 2))
    del history[:-HISTORY]
    avg_day = sum(history) / len(history)
    rest = max(0.0, avg_day) * max(0.0, days_left)
    extra = max(0.0, next_fee - current_fee)
    ev_gain, zone_gain = ev_a - ev_b, zone_a - zone_b
    if abs(adj_a - adj_b) < 0.5 and ev_gain < EV_UNMET_MIN_KWH and zone_gain < ZONE_UNMET_MIN_CH:
        verdict = "not_limiting"
    elif rest > extra:
        verdict = "worth_it"
    elif ev_gain >= EV_UNMET_MIN_KWH or zone_gain >= ZONE_UNMET_MIN_CH:
        verdict = "comfort"
    else:
        verdict = "not_worth"
    return {
        "verdict": verdict, "current_kw": current_kw, "next_kw": next_kw,
        "extra_cost_nok": round(extra, 2), "saving_per_day_nok": round(per_day, 2),
        "saving_avg_day_nok": round(avg_day, 2), "days_averaged": len(history),
        "saving_rest_of_month_nok": round(rest, 2), "days_left": round(days_left, 1),
        "ev_missing_kwh": [round(ev_a, 1), round(ev_b, 1)], "room_too_cold_ch": [round(zone_a, 1), round(zone_b, 1)],
    }
