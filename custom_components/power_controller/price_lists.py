"""Energy price lists (2.17.0): Norgespris and strømstøtte values and (2.17.2) the supplier's mark-up
per kWh and fixed monthly fee, each list valid from a date.

Like the grid tariff, a new list (e.g. the authorities' prices and volumes from 1 January next
year) can be entered in advance and takes over on its date. All prices are NOK/kWh excl. VAT;
``support_rate`` is a fraction (0.9 = 90 %).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from datetime import date
import uuid

PRICE_LIST_FIELDS = ("norgespris_nok", "norgespris_volume_kwh", "support_threshold_nok", "support_rate",
                     "support_volume_kwh", "supplier_markup_nok", "supplier_monthly_fee_nok")
# (min, max) per field – plausibility limits for the editor
PRICE_LIST_LIMITS = {
    "norgespris_nok": (0.0, 10.0), "norgespris_volume_kwh": (0.0, 100000.0),
    "support_threshold_nok": (0.0, 10.0), "support_rate": (0.0, 1.0), "support_volume_kwh": (0.0, 100000.0),
    "supplier_markup_nok": (-1.0, 10.0), "supplier_monthly_fee_nok": (0.0, 10000.0),
}


@dataclass
class PriceList:
    id: str
    name: str
    valid_from: str                      # ISO date
    norgespris_nok: float = 0.40
    norgespris_volume_kwh: float = 5000.0
    support_threshold_nok: float = 0.77
    support_rate: float = 0.90
    support_volume_kwh: float = 5000.0
    # the electricity supplier (2.17.2): mark-up per kWh on top of every price model, fixed fee per month
    supplier_markup_nok: float = 0.0
    supplier_monthly_fee_nok: float = 0.0

    @property
    def valid_from_date(self) -> date:
        return date.fromisoformat(self.valid_from)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PriceList":
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in d.items() if k in known}
        for k in PRICE_LIST_FIELDS:
            if k in data:
                data[k] = float(data[k])
        data.setdefault("id", uuid.uuid4().hex[:8])
        data.setdefault("name", "Price list")
        data.setdefault("valid_from", "2000-01-01")
        date.fromisoformat(data["valid_from"])
        return cls(**data)


class PriceListSchedule:
    def __init__(self, lists: list[PriceList] | None = None) -> None:
        self.lists: list[PriceList] = sorted(lists or [PriceList("base", "Prices", "2000-01-01")],
                                             key=lambda v: v.valid_from)

    def sort(self) -> None:
        self.lists.sort(key=lambda v: v.valid_from)

    def version_for(self, day: date) -> PriceList:
        chosen = self.lists[0]
        for v in self.lists:
            if v.valid_from_date <= day:
                chosen = v
        return chosen

    def get(self, list_id: str) -> PriceList | None:
        return next((v for v in self.lists if v.id == list_id), None)

    def update(self, list_id: str, data: dict) -> list[str]:
        """Edit one list. Returns error texts (nothing changed when there are errors)."""
        pl = self.get(list_id)
        if pl is None:
            return ["Unknown price list"]
        errors: list[str] = []
        new = dict(pl.to_dict())
        if "name" in data:
            new["name"] = str(data["name"] or "").strip()[:60] or pl.name
        if "valid_from" in data:
            try:
                date.fromisoformat(str(data["valid_from"]))
                new["valid_from"] = str(data["valid_from"])
            except ValueError:
                errors.append("Valid from must be a date")
            if any(v.id != list_id and v.valid_from == new["valid_from"] for v in self.lists):
                errors.append("Another price list starts on the same date")
        for k in PRICE_LIST_FIELDS:
            if k in data:
                try:
                    val = float(data[k])
                except (TypeError, ValueError):
                    errors.append(f"{k} must be a number")
                    continue
                lo, hi = PRICE_LIST_LIMITS[k]
                if not lo <= val <= hi:
                    errors.append(f"{k} must be between {lo:g} and {hi:g}")
                new[k] = val
        if errors:
            return errors
        for k, v in new.items():
            setattr(pl, k, v)
        self.sort()
        return []

    def add(self, valid_from: str, name: str | None = None) -> PriceList:
        """A new list copied from the one in effect on its start date."""
        day = date.fromisoformat(valid_from)
        if any(v.valid_from == valid_from for v in self.lists):
            raise ValueError("A price list already starts on that date")
        src = self.version_for(day)
        new = PriceList.from_dict({**src.to_dict(), "id": uuid.uuid4().hex[:8],
                                   "name": name or f"Prices from {day.isoformat()}", "valid_from": valid_from})
        self.lists.append(new)
        self.sort()
        return new

    def remove(self, list_id: str) -> None:
        if len(self.lists) <= 1:
            raise ValueError("The last price list cannot be deleted")
        self.lists = [v for v in self.lists if v.id != list_id]

    def to_list(self) -> list[dict]:
        return [v.to_dict() for v in self.lists]

    @classmethod
    def from_list(cls, data: list[dict] | None) -> "PriceListSchedule":
        if not data:
            return cls()
        return cls([PriceList.from_dict(v) for v in data])
