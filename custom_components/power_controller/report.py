"""Consumption report (2.20.0, owner's item #19).

A daily ledger, filled every hour from what Power Controller measures:

* the house's total from the grid meter (kWh) and its cost (all-in hourly price incl. VAT:
  energy after the price model + supplier mark-up + grid energy charge + fees),
* each device's kWh and cost (its power sensor, or the estimate used everywhere else),
* the hour peak (kWh) of the day.

"Other" is the part of the total no configured device explains (lights, cooking, fridge …).
Days before the update can be filled from the grid meter's statistics in Home Assistant – the
total only (no devices, no cost). The fixed monthly parts of the bill (capacity charge, supplier's
monthly fee) are not in the hourly ledger.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

KEEP_DAYS = 1830                   # five years (2.22.0; was 800 days)
PERIODS = {"day": 31, "week": 26, "month": 13, "year": 5}
CATEGORY_BY_TYPE = {
    "climate_heating": "Heating", "climate_hotwater": "Hot water", "ev_charger": "EV charging",
    "appliance": "Appliances", "simple_appliance": "Appliances", "switch": "Switches",
    "pipe_heating": "Frost protection",     # 2.25.0
}
OTHER = "Other (not configured)"


# What studies found – shown next to the benchmark as context, quoted, not as targets. They are
# not directly comparable (other countries, tariffs, devices, years). Keep the wording faithful.
BENCHMARK_SOURCES = [
    {"topic": "Predictive heating control (field test)",
     "finding": "19 % less heating energy (95 % CI 13–24 %) and 23–34 % lower annual heating cost for an "
                "air-to-air heat pump with electric backup, January–March 2023, Indiana (USA).",
     "source": "Pergantis et al., Field demonstration of predictive heating control for an all-electric house "
               "in a cold climate, Applied Energy (2024)", "url": "https://arxiv.org/abs/2402.07032"},
    {"topic": "Spot-price control of hot-water tanks (Norway)",
     "finding": "Shifting to cheap hours gave little economic benefit to consumers – extra heat losses eat much of "
                "it; the best case came mainly from lower peak power.",
     "source": "Gibbons & Javed, Analysing the Economic Viability of Implicit Demand Response Control of Thermal "
               "Energy Storage in Hot Water Tanks, Energies 15(24) 9314 (2022)",
     "url": "https://doi.org/10.3390/en15249314"},
    {"topic": "Price-based heating control (Norwegian houses, simulation)",
     "finding": "Saves money where prices vary a lot during the day; otherwise the extra energy used for "
                "heating can outweigh the cheaper hours.",
     "source": "Clauß, Stinner, Sartori, Georges, Predictive rule-based control to activate the energy flexibility "
               "of Norwegian residential buildings, Applied Energy 237 (2019) 500–518",
     "url": "https://doi.org/10.1016/j.apenergy.2018.12.074"},
    {"topic": "Smart EV charging (Norway, 2019–2023)",
     "finding": "Flexible charging saved more during the energy price crisis; how much depends strongly on when "
                "the car is plugged in.",
     "source": "Brockmann & Guajardo, Smart charging costs in the times of the energy price crisis, "
               "NHH Discussion Paper 2024/13", "url": "https://swopec.hhs.se/nhhfms/abs/nhhfms2024_013.htm"},
]


class ConsumptionLedger:
    def __init__(self, days: dict[str, dict] | None = None) -> None:
        self.days: dict[str, dict] = dict(days or {})

    # ------------------------------------------------------------------ recording
    def add_hour(self, ts: datetime, grid_kwh: float, price_nok_kwh: float | None, dev_kwh: dict[str, float]) -> None:
        key = ts.date().isoformat()
        day = self.days.get(key)
        if day is None or day.get("backfilled"):
            day = self.days[key] = {"kwh": 0.0, "nok": 0.0, "peak": 0.0, "hours": 0, "dev": {}}
        grid = max(0.0, float(grid_kwh or 0.0))
        price = float(price_nok_kwh) if price_nok_kwh is not None else None
        day["kwh"] = round(day["kwh"] + grid, 4)
        if price is not None:
            day["nok"] = round(day["nok"] + grid * price, 4)
        day["peak"] = round(max(day.get("peak", 0.0), grid), 4)
        day["hours"] = int(day.get("hours", 0)) + 1
        for eid, kwh in dev_kwh.items():
            k = max(0.0, float(kwh or 0.0))
            if k <= 0:
                continue
            cur = day["dev"].setdefault(eid, [0.0, 0.0])
            cur[0] = round(cur[0] + k, 4)
            if price is not None:
                cur[1] = round(cur[1] + k * price, 4)
        self._trim()

    def backfill_day(self, d: date, kwh: float) -> bool:
        """Grid total for a day before Power Controller recorded it (meter statistics)."""
        key = d.isoformat()
        if key in self.days:
            return False
        self.days[key] = {"kwh": round(max(0.0, float(kwh)), 4), "nok": None, "peak": None, "hours": 24,
                          "dev": {}, "backfilled": True}
        return True

    def _trim(self) -> None:
        for old in sorted(self.days)[:-KEEP_DAYS]:
            self.days.pop(old, None)

    # ------------------------------------------------------------------ reporting
    @staticmethod
    def bucket_start(d: date, period: str) -> date:
        if period == "week":
            return d - timedelta(days=d.weekday())
        if period == "month":
            return d.replace(day=1)
        if period == "year":
            return d.replace(month=1, day=1)
        return d

    @staticmethod
    def bucket_label(start: date, period: str) -> str:
        if period == "week":
            return f"Week {start.isocalendar()[1]} {start.isocalendar()[0]}"
        if period == "month":
            return start.strftime("%b %Y")
        if period == "year":
            return str(start.year)
        return start.strftime("%a %d %b")

    def report(self, period: str, today: date, devices: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """``devices``: eid -> {"name", "type"}. Buckets oldest first, the running one last."""
        period = period if period in PERIODS else "day"
        n = PERIODS[period]
        starts: list[date] = []
        cur = self.bucket_start(today, period)
        for _ in range(n):
            starts.append(cur)
            prev = cur - timedelta(days=1)
            cur = self.bucket_start(prev, period)
        starts.reverse()
        index = {s: i for i, s in enumerate(starts)}
        buckets = [{"start": s.isoformat(), "label": self.bucket_label(s, period), "kwh": 0.0, "nok": 0.0,
                    "nok_complete": True, "peak": 0.0, "days": 0, "backfilled_days": 0,
                    "categories": {}, "devices": {}} for s in starts]
        for key, day in self.days.items():
            d = date.fromisoformat(key)
            b = index.get(self.bucket_start(d, period))
            if b is None:
                continue
            row = buckets[b]
            row["days"] += 1
            row["kwh"] += float(day.get("kwh") or 0.0)
            if day.get("nok") is None:
                row["nok_complete"] = False
            else:
                row["nok"] += float(day["nok"])
            row["peak"] = max(row["peak"], float(day.get("peak") or 0.0))
            if day.get("backfilled"):
                row["backfilled_days"] += 1
                continue
            explained = 0.0
            for eid, (kwh, nok) in day.get("dev", {}).items():
                dev = row["devices"].setdefault(eid, [0.0, 0.0])
                dev[0] += kwh
                dev[1] += nok
                cat = CATEGORY_BY_TYPE.get(str(devices.get(eid, {}).get("type")), OTHER)
                row["categories"][cat] = row["categories"].get(cat, 0.0) + kwh
                explained += kwh
            other = max(0.0, float(day.get("kwh") or 0.0) - explained)
            row["categories"][OTHER] = row["categories"].get(OTHER, 0.0) + other
        for row in buckets:
            row["kwh"] = round(row["kwh"], 2)
            row["nok"] = round(row["nok"], 2)
            row["peak"] = round(row["peak"], 2)
            row["categories"] = {k: round(v, 2) for k, v in row["categories"].items()}
            row["devices"] = {k: [round(v[0], 2), round(v[1], 2)] for k, v in row["devices"].items()}
        order = list(dict.fromkeys(list(CATEGORY_BY_TYPE.values()) + [OTHER]))
        return {"period": period, "buckets": buckets, "categories": order,
                "devices": {eid: {"name": m.get("name", eid), "category": CATEGORY_BY_TYPE.get(str(m.get("type")), OTHER)}
                            for eid, m in devices.items()},
                "first_day": min(self.days) if self.days else None}

    def to_dict(self) -> dict[str, dict]:
        return self.days

    @classmethod
    def from_dict(cls, data: dict | None) -> "ConsumptionLedger":
        return cls(data if isinstance(data, dict) else None)
