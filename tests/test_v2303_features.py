"""2.30.3: the overload settings are explained – manual, help texts and form say the same."""
import json
import re
from pathlib import Path

import pytest

from custom_components.power_controller.overload import OAParams

ROOT = Path(__file__).parents[1]
PC = ROOT / "custom_components" / "power_controller"
# form field -> (parameter, start of its row in the manual)
FIELDS = {
    "oa_delay_5_min": ("delay_5_min", "Acceptance time at 5 % overload"),
    "oa_delay_20_min": ("delay_20_min", "Acceptance time at 20 % overload"),
    "oa_ramp_5_min": ("ramp_5_min", "Ramp-down time at 5 % overload"),
    "oa_ramp_20_min": ("ramp_20_min", "Ramp-down time at 20 % overload"),
    "oa_recover_fast_min": ("recover_fast_min", "Recovery time at 80 % load or less"),
    "oa_recover_slow_min": ("recover_slow_min", "Recovery time at 100 % load"),
    "oa_hard_ratio": ("hard_ratio", "Immediate limit from"),
}


def _steps() -> list[dict]:
    text = (PC / "strings.json").read_text(encoding="utf-8")
    assert text == (PC / "translations" / "en.json").read_text(encoding="utf-8")
    j = json.loads(text)
    return [j["config"]["step"]["user"], j["options"]["step"]["hub_settings"]]


def _row(label: str) -> list[float]:
    """Default, B/C/D, K/Z and gG from the manual's table of values."""
    manual = (ROOT / "docs" / "USER_MANUAL.md").read_text(encoding="utf-8")
    line = re.search(rf"^\| {re.escape(label)} \| (\d.*)\|$", manual, re.M)
    assert line, label
    return [float(re.match(r"\s*([\d.]+)", c)[1]) for c in line[1].split("|")]


@pytest.mark.parametrize("field", FIELDS)
def test_manual_form_and_help_text_agree(field):
    attr, label = FIELDS[field]
    default, breaker, strict, fuse = _row(label)
    assert default == getattr(OAParams(), attr)
    lo, hi, step = map(float, re.search(rf'"{attr}", ([\d.]+), ([\d.]+), ([\d.]+)\)',
                                        (PC / "config_flow.py").read_text(encoding="utf-8")).groups())
    for v in (breaker, strict, fuse):          # the form accepts every recommended value
        assert lo <= v <= hi and abs(v / step - round(v / step)) < 1e-6
    for st in _steps():
        assert st["data"][field].startswith(label)
        h = st["data_description"][field]
        if "Breaker type" in h:
            assert f"B, C or D: {breaker:g}." in h and f"(K, Z): {strict:g}." in h and f"gG: {fuse:g}." in h
        else:
            assert breaker == strict == fuse and f"{fuse:g} suits most" in h


def test_the_examples_in_the_manual():
    p = OAParams()
    assert (p.delay_min(1.2), p.ramp_min(1.2)) == (2.0, 5.0)
    assert round(p.delay_min(1.10), 1) == 7.3 and round(p.ramp_min(1.10), 1) == 8.3
