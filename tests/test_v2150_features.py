"""2.15.0: second round of the owner's operating experience."""
from datetime import datetime, timezone

from custom_components.power_controller.appliance_model import pretty_state
from custom_components.power_controller.const import TARIFF_BUFFER_KWH
from custom_components.power_controller.price_engine import EnergyPriceEngine


def test_accepted_step_is_not_planned_into_the_next_month():
    e = EnergyPriceEngine()
    e.set_selected_tariff_kw(5.0)
    e.approved_tariff_kw = 10.0
    e._apply_active_step()
    start = datetime(2026, 11, 30, 20, 0, tzinfo=timezone.utc)
    caps = e.hourly_cap_series_72h(start, 72)
    # hour index of 1 December 00:00 is 4; from there the selected step applies
    assert caps[4] == 5.0 - TARIFF_BUFFER_KWH and caps[40] == 5.0 - TARIFF_BUFFER_KWH
    assert caps[3] >= 5.0 - TARIFF_BUFFER_KWH               # still November


def test_appliance_state_is_friendly():
    assert pretty_state("BSH.Common.EnumType.OperationState.DelayedStart") == "Delayed start"
    assert pretty_state("BSH.Common.EnumType.OperationState.Finished") == "Finished"
    assert pretty_state("Pause") == "Pause"
    assert pretty_state(None) is None and pretty_state("unknown") is None
