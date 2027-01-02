"""Constants, enumerations, and 230V IT electrical helpers for Power Controller."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
try:
    from enum import StrEnum
except ImportError:
    class StrEnum(str, Enum):
        pass

DOMAIN = "power_controller"

VERSION = "2.31.0"  # keep in sync with manifest.json (used for frontend cache busting)


PLATFORMS: list[str] = [
    "sensor",
    "binary_sensor",
    "switch",
    "number",
    "select",
    "datetime",
]

# Entry types inside ConfigEntry.data["entry_type"]
ENTRY_TYPE_HUB = "hub"
ENTRY_TYPE_DEVICE = "device"
ENTRY_TYPE_ZONE = "thermal_zone"

# Grid electrical constants (Norwegian 230V IT/TT delta system)
NOMINAL_VOLTAGE_IT = 230.0
PLANNING_HORIZON_HOURS = 72
TARIFF_BUFFER_KWH = 0.15
SAFE_MODE_MAX_KW = 3.0
STARTUP_GRACE_S = 180              # no safe mode while waiting for the first grid reading after start-up
SAFE_MODE_LATCH_S = 120            # a real outage (grid reading missing this long) latches safe mode to the end of the hour

# Anti-cycling & OCPP guardrails
MIN_CLIMATE_SWITCH_SECONDS = 300   # 5 minutes
MIN_RELAY_SWITCH_SECONDS = 120     # 2 minutes
# 2.22.2: a water heater's relay – at least 15 min between two changes, by anyone (not for an overload)
MIN_HOTWATER_RELAY_SECONDS = 900
# 2.22.2: a relay switched back by something else this often within the window -> leave it alone
RELAY_FOREIGN_MAX = 3
RELAY_FOREIGN_WINDOW_S = 3600
RELAY_BACKOFF_S = 3600
MIN_EV_PAUSE_SECONDS = 600         # 10 minutes
EV_START_RETRY_S = 60              # Charge Control on: wait this long for the session before trying again
EV_PAUSE_VERIFY_URGENT_S = 60      # 2.23.0: still charging this long after 0 A in safe mode / at risk -> Charge Control off
EV_PAUSE_FRESH_S = 20             # 2.23.2: a power/current reading counts for the pause check only when reported this long after 0 A
PLAN_NEXT_HOUR_MIN = 55.0         # 2.23.3: a plan made this late in the hour starts with the next hour
PLAN_SLOT_MIN_LEFT_MIN = 5.0      # 2.23.3: a quarter with less time left than this takes no new EV energy
EV_FINISH_H = 1.0                 # 2.23.3: a running charge with at most this long left at the charger's power goes on to the target
EV_FINISH_CAR_PAUSE_S = 900       # 2.23.3: ... also while the car pauses by itself (SuspendedEV) this long
# 2.24.0: EV charging losses. A charging car spends a roughly fixed power on the battery heating and
# its electronics, so the loss share is high at low current and in the cold. The settings give the
# loss at the optimal "from" current at a warm and a cold outdoor temperature.
EV_LOSS_WARM_T_C = 15.0           # outdoor temperature of the "warm" loss setting
EV_LOSS_COLD_T_C = -10.0          # outdoor temperature of the "cold" loss setting
EV_LOSS_MAX = 0.6                 # never more than this share of the energy is counted as lost
EV_BATTERY_COOL_H = 3.0           # after plug-in the battery is warm; cold after this many hours
EV_HIGH_CURRENT_LOSS = 0.05       # above the optimal current: extra cost as this share of the price
EV_HOUSE_AVG_S = 300              # 2.24.0: the EV share of the hour uses the house load averaged this long
EV_RESUME_MARGIN_A = 2            # 2.24.0: after a pause for the hour allowance, resume with this much margin
EV_PAUSE_VERIFY_S = 300            # ... after a planned pause
EV_START_MAX_TRIES = 3             # ... then give up (notification) until the restart pause has passed
MIN_OCPP_COMMAND_INTERVAL_S = 15   # 15 seconds between set_charge_rate calls
SENSOR_STALE_DEFAULT_S = 120       # 2 minutes stale sensor fallback

# Tariff tiers (Norwegian kapasitetsledd steps in kW)
# Capacity steps (kapasitetsledd) are NOT hard-coded: they come from the user-editable
# grid tariff (grid_tariff.py). The tariff select shows the upper bound of the step the
# user wants to stay inside ("5 kW" = stay in the 2–5 kW step).

# Planner
PLANNER_TIME_LIMIT_S = 20.0        # hard cap on solver wall time
MAX_PREHEAT_C = 2.0                # max degrees above target the planner may pre-heat a zone
# 2.24.0: below "comfort − tolerance" the plan pays this much per °C and hour (bedrooms less than
# the firm limit on heating while someone sleeps, so a bedroom still waits for the wake-up)
COMFORT_FIRM_NOK = 5000.0
COMFORT_FIRM_BEDROOM_NOK = 500.0
HOTWATER_AMBIENT_C = 20.0
HOTWATER_LEGIONELLA_C = 70.0
HOTWATER_PRIORITY_BAND_C = 5.0      # 2.29.3: profile Hot Water keeps the tank this close to its nominal temperature
HOTWATER_LEGIONELLA_HOURS = 2
HOTWATER_LEGIONELLA_INTERVAL_DAYS = 7      # normal time between two legionella cycles
HOTWATER_LEGIONELLA_WARN_DAYS = 8          # 2.30.0: the cycle has day 7 to run; the warning comes after that
HOTWATER_LEGIONELLA_WINDOW_H = 22          # a due cycle ends within this time, clear of the warning


class GridMode(StrEnum):
    """House operating mode."""
    HOME = "Home"
    AWAY = "Away"
    ARRIVING = "Arriving"


class PriceModel(StrEnum):
    """Household energy price regime."""
    NORGESPRIS = "norgespris"
    SPOT_SUPPORT = "spot_support"   # spot + strømstøtte
    SPOT = "spot"


PRICE_MODEL_LABELS: dict[str, str] = {
    PriceModel.NORGESPRIS: "Norgespris",
    PriceModel.SPOT_SUPPORT: "Spot + electricity support",
    PriceModel.SPOT: "Spot",
}


class PriorityProfile(StrEnum):
    """Preset priority profiles."""
    NORMAL = "Normal"
    COMFORT = "Comfort"
    HOT_WATER = "Hot Water"          # 2.29.3
    EV_BOOST = "EV Boost"
    ECONOMY = "Economy"


class DeviceType(StrEnum):
    """Controllable load types."""
    EV_CHARGER = "ev_charger"
    CLIMATE_HEATING = "climate_heating"
    CLIMATE_HOTWATER = "climate_hotwater"
    SWITCH = "switch"
    APPLIANCE = "appliance"          # household appliance (dishwasher, oven, washer …): planned around, started by the user
    SIMPLE_APPLIANCE = "simple_appliance"   # 2.14.0: simple uncontrolled consumer (coffee maker, kettle …)
    PIPE_HEATING = "pipe_heating"    # 2.25.0: frost-protection cable on water pipes (switch)


# never controlled by Power Controller – only planned around (forecast) and shown
READ_ONLY_TYPES = frozenset({DeviceType.APPLIANCE, DeviceType.SIMPLE_APPLIANCE})


class PhasePair(StrEnum):
    """230V IT delta conductor pairs."""
    L1_L2 = "L1-L2"
    L2_L3 = "L2-L3"
    L1_L3 = "L1-L3"


class DistStatus(StrEnum):
    """Real-time distribution state per object."""
    PRIORITIZED = "Prioritized"
    REDISTRIBUTING = "Redistributing"
    HOLD = "Hold"
    UNCOMMITTED = "Uncommitted"


class InsulationClass(StrEnum):
    """Building envelope presets for seeding 1R1C thermal parameters."""
    OLD = "Old"
    STANDARD = "Standard"
    TEK17 = "TEK17"


# Config keys - Hub sensors
CONF_ACTIVE_POWER_SENSOR = "active_power_sensor"
CONF_MONTHLY_ENERGY_SENSOR = "monthly_energy_sensor"
# 2.25.0: the grid system (230 V IT three-phase as before, or single-phase 230 V IT: one conductor
# pair L1-L2 – both conductors carry the same current, there is no L3)
CONF_GRID_SYSTEM = "grid_system"
GRID_IT_3PH = "it_3ph"
GRID_IT_1PH = "it_1ph"
GRID_SYSTEM_LABELS = {GRID_IT_3PH: "230 V IT, three-phase (L1, L2, L3)",
                      GRID_IT_1PH: "230 V IT, single-phase (L1-L2)"}
# 2.26.0: how the house is used – a primary residence (lived in, away now and then) or a cabin / part-time
# house (empty, stayed in now and then). Not set: part-time with a booking calendar, else primary.
CONF_RESIDENCE_TYPE = "residence_type"
RESIDENCE_PRIMARY = "primary"
RESIDENCE_PART_TIME = "part_time"
RESIDENCE_LABELS = {RESIDENCE_PRIMARY: "Primary residence (lived in; Departure before Arrival)",
                    RESIDENCE_PART_TIME: "Cabin / part-time house (stays; Arrival before Departure)"}
CONF_CURRENT_L1_SENSOR = "current_l1_sensor"
CONF_CURRENT_L2_SENSOR = "current_l2_sensor"
CONF_CURRENT_L3_SENSOR = "current_l3_sensor"
CONF_NORDPOOL_SENSOR = "nordpool_sensor"
CONF_WORKDAY_SENSOR = "workday_sensor"
CONF_CONTROL_HVAC_MODE = "control_hvac_mode"   # 2.18.0: heater mode while controlled (e.g. heat)
CONF_CONTROL_FAN_MODE = "control_fan_mode"     # 2.18.0: fan speed while controlled (e.g. auto)
CONF_OPERATOR_STATISTIC = "operator_statistic"   # 2.23.0: grid operator's hourly values (long-term statistic id)
CONF_SPOT_FORECAST_ENTITY = "spot_forecast_entity"   # 2.19.0: optional external spot forecast
CONF_STATUS_NAME = "status_name"               # the device's name in the Nynorsk status text (2.17.2)
CONF_PRESENCE_ENTITY = "presence_entity"       # input_text from the presence automation (2.15.2)
# 2.25.0: booking calendar (a house used now and then) – optional; empty = Mode / Arrival / Departure as before
CONF_BOOKING_CALENDAR = "booking_calendar"
CONF_BOOKING_ECO_GAP_H = "booking_eco_gap_h"             # shorter gap between two stays: eco, not Away
CONF_BOOKING_ALLDAY_ARRIVAL = "booking_allday_arrival"   # all-day event: arrival time (12:00)
CONF_BOOKING_ALLDAY_DEPARTURE = "booking_allday_departure"   # all-day event: departure time (16:00)
CONF_OUTDOOR_TEMP_SENSOR = "outdoor_temp_sensor"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_EXTERNAL_LIMIT_SENSOR = "external_limit_sensor"
CONF_SENSOR_TIMEOUT_S = "sensor_timeout_s"
CONF_HOUR_ENERGY_SENSOR = "hour_energy_sensor"     # optional kWh utility meter that resets every hour
CONF_NOTIFY_SERVICE = "notify_service"              # e.g. notify.mobile_app_pixel
CONF_NOTIFY_QUIET_START = "notify_quiet_start"
CONF_NOTIFY_QUIET_END = "notify_quiet_end"
CONF_VOLTAGE_L12_SENSOR = "voltage_l1_l2_sensor"
CONF_VOLTAGE_L23_SENSOR = "voltage_l2_l3_sensor"
CONF_VOLTAGE_L31_SENSOR = "voltage_l3_l1_sensor"

# Config keys - Overload Acceptance (minutes / ratio), hub options
CONF_OA_DELAY_5 = "oa_delay_5_min"
CONF_OA_DELAY_20 = "oa_delay_20_min"
CONF_OA_RAMP_5 = "oa_ramp_5_min"
CONF_OA_RAMP_20 = "oa_ramp_20_min"
CONF_OA_RECOVER_FAST = "oa_recover_fast_min"
CONF_OA_RECOVER_SLOW = "oa_recover_slow_min"
CONF_OA_HARD_RATIO = "oa_hard_ratio"
OA_CONF_MAP: dict[str, str] = {
    "delay_5_min": CONF_OA_DELAY_5,
    "delay_20_min": CONF_OA_DELAY_20,
    "ramp_5_min": CONF_OA_RAMP_5,
    "ramp_20_min": CONF_OA_RAMP_20,
    "recover_fast_min": CONF_OA_RECOVER_FAST,
    "recover_slow_min": CONF_OA_RECOVER_SLOW,
    "hard_ratio": CONF_OA_HARD_RATIO,
}

# Config keys - Thermal Zone
CONF_ZONE_ID = "zone_id"
CONF_ZONE_NAME = "zone_name"
CONF_ZONE_AREA_M2 = "zone_area_m2"
CONF_INSULATION_CLASS = "insulation_class"
CONF_WINDOW_SENSOR = "window_sensor"

# Config keys - Common Device
CONF_DEVICE_TYPE = "device_type"
CONF_PHASE_PAIR = "phase_pair"
CONF_NOMINAL_POWER_KW = "nominal_power_kw"
CONF_NOMINAL_CURRENT_A = "nominal_current_a"
CONF_TARGET_ENTITY = "target_entity"
CONF_POWER_SENSOR = "power_sensor"
CONF_SCHEDULE_ENTITY = "schedule_entity"
CONF_HEATING_COEFFICIENT = "heating_coefficient"
# Lending margin for stepless heaters: keep max(0.2 kW, 15 % of the grant) as headroom
LEND_MARGIN_KW = 0.2
LEND_MARGIN_FRACTION = 0.15
CONF_HEATER_KIND = "heater_kind"     # how the device delivers power (information for PC)
HEATER_STEPLESS = "stepless"         # modulates its power (heat pump, inverter)
HEATER_ON_OFF = "on_off"             # full power or nothing (panel heater, cable, element)
# 2.22.0: floor heating whose thermostat measures the FLOOR (comfort / eco are floor temperatures)
CONF_FLOOR_SENSOR_MODE = "floor_sensor_mode"   # the room temperature sensor is the floor sensor
CONF_AIR_TEMP_SENSOR = "air_temp_sensor"       # optional: the room's air temperature (the floor loses heat to it)
FLOOR_DEFAULT_AIR_C = 20.0           # air temperature assumed without an air sensor
FLOOR_MAX_PREHEAT_C = 1.5            # a warm floor stores heat, but more than this is uncomfortable
FLOOR_LEARN_MIN_DELTA_C = 0.1        # the thermostat just holds the floor: such a step teaches nothing
HOTWATER_SENSOR_WARN_S = 30 * 60     # switch / tank sensor silent this long -> warning
DEVICE_DEAD_S = 30 * 60              # 2.21.0: a device's control / power / status entity unavailable this long -> warning
ROOM_TEMP_SILENT_S = 3 * 3600        # 2.21.0: a room thermometer with no reading this long -> warning
HOTWATER_SAFE_MODE_S = 2 * 3600      # tank temperature silent this long -> hot-water safe mode (heat)
HVAC_ACTION_MAX_AGE_S = 300
COMMIT_GRACE_S = 30 * 60             # after commit / start-up: regulated heaters may be adjusted sooner ...
COMMIT_GRACE_COMMANDS = 3            # ... up to this many commands at the normal (short) interval          # hvac_action counts as live power only if reported within 5 min

# Config keys - pipe heating cable (2.25.0)
CONF_PIPE_TEMP_SENSOR = "pipe_temp_sensor"          # optional: the pipe's temperature -> virtual thermostat
CONF_PIPE_OUTDOOR_SENSOR = "pipe_outdoor_sensor"    # optional: outdoor temperature at the pipe (else the hub's)
CONF_PIPE_ON_C = "pipe_on_c"
CONF_PIPE_OFF_C = "pipe_off_c"
CONF_PIPE_CRITICAL_C = "pipe_critical_c"
CONF_PIPE_HOURS_TABLE = "pipe_hours_table"          # "5:0, 0:2, -5:6, -10:12, -15:24" (°C : hours per day)
CONF_PIPE_WIND_FACTOR = "pipe_wind_factor"          # °C colder per m/s of wind
CONF_PIPE_MAX_SWITCH_HOUR = "pipe_max_switch_hour"  # 0 = no limit
CONF_PIPE_MAX_SWITCH_DAY = "pipe_max_switch_day"    # 0 = no limit
PIPE_MIN_SWITCH_S = 60                              # never two switchings of a cable within a minute
PIPE_LIMITER_PAUSE_S = 600                          # 2.30.2: cut by the limiter: off at least this long (its switchings are not counted)

# Config keys - EV Charger
CONF_EV_AVAILABILITY_SWITCH = "ev_availability_switch"
CONF_EV_CHARGE_SWITCH = "ev_charge_switch"
CONF_EV_TRANSACTION_SENSOR = "ev_transaction_sensor"
CONF_EV_TARGET_SOC_ENTITY = "ev_target_soc_entity"
CONF_EV_STATUS_SENSOR = "ev_status_sensor"                 # OCPP connector status (Charging, SuspendedEV, …)
CONF_EV_OFFERED_SENSOR = "ev_offered_current_sensor"       # current offered to the EV [A]
CONF_EV_SESSION_ENERGY_SENSOR = "ev_session_energy_sensor" # energy this session [kWh]
CONF_EV_CAR_LIMIT_ENTITY = "ev_car_current_limit_entity"   # car-side ampere limiter (number/input_number)
CONF_EV_CURRENT_SENSOR = "ev_current_sensor"               # measured charging current [A] (OCPP current import)

# OCPP connector status -> readable text and whether energy flows / the car is plugged in
EV_STATUS_TEXT: dict[str, tuple[str, bool, bool]] = {
    # key (lower case): (text, charging, plugged in)
    "available": ("Not connected", False, False),
    "preparing": ("Connected – waiting to start", False, True),
    "charging": ("Charging", True, True),
    "suspendedev": ("Paused by the car", False, True),
    "suspendedevse": ("Paused by the charger", False, True),
    "finishing": ("Finishing", False, True),
    "reserved": ("Reserved", False, False),
    "unavailable": ("Charger unavailable", False, False),
    "faulted": ("Charger fault", False, False),
}   # the car's own charge limit (number/input_number)
CONF_EV_CONNECTED_SENSOR = "ev_connected_sensor"
CONF_EV_SOC_SENSOR = "ev_soc_sensor"
CONF_EV_BATTERY_KWH = "ev_battery_kwh"
CONF_EV_MIN_CURRENT_A = "ev_min_current_a"
CONF_EV_CONN_ID = "ev_conn_id"
# 2.29.0
CONF_LEGIONELLA_TEMP_C = "legionella_temp_c"        # the tank counts as treated at this temperature ...
CONF_LEGIONELLA_HOLD_MIN = "legionella_hold_min"    # ... kept this many minutes (0 = reached is enough)
HOTWATER_LEGIONELLA_HOLD_MIN = 120
CONF_OTHER_HEAT = "other_heat"                      # zone: none / empty / pause (external_heat.py)
EVENT_COMMAND = "power_controller_command"          # fired with the context of every command (logbook.py)
# 2.28.0: what the car itself tells (read only)
CONF_EV_OUTDOOR_SENSOR = "ev_outdoor_sensor"           # outdoor temperature measured by the car
CONF_EV_LOCATION = "ev_location_entity"                # device tracker: charging only while the car is home
CONF_EV_PREHEAT_CALENDAR = "ev_preheat_calendar"       # an event's start = the car must be warm
CONF_EV_TIMER_SWITCH = "ev_timer_switch"               # the car's own charge timer
CONF_EV_TIMER_START = "ev_timer_start"
CONF_EV_TIMER_STOP = "ev_timer_stop"
CONF_EV_CLIMATE_ENTITY = "ev_climate_entity"           # the car's climate is running
CONF_EV_CLIMATE_REQUEST = "ev_climate_request_sensor"  # who asked for it (timer, now_from_remote, …)
CONF_EV_CLIMATE_LEFT = "ev_climate_time_left_sensor"   # minutes left

# Config keys - Climate Heating & Hotwater
CONF_ROOM_TEMP_SENSOR = "room_temp_sensor"
CONF_WATER_TEMP_SENSOR = "water_temp_sensor"
CONF_COMFORT_TEMP_ENTITY = "comfort_temp_entity"
CONF_ECO_TEMP_ENTITY = "eco_temp_entity"
CONF_OOT_TEMP_ENTITY = "oot_temp_entity"
CONF_NOMINAL_TEMP_ENTITY = "nominal_temp_entity"
CONF_MIN_TEMP_ENTITY = "min_temp_entity"
CONF_ENABLE_PI_GOVERNOR = "enable_pi_governor"
CONF_DAILY_QUOTA_HOURS = "daily_quota_hours"
CONF_TANK_VOLUME_L = "tank_volume_l"
CONF_ROOM_TYPE = "room_type"           # living_room | bedroom (heating, 2.14.0)
CONF_COMFORT_DURING = "comfort_during"   # occupancy states needing comfort (heating)
CONF_HOME_OFFICE_WEEKDAYS = "home_office_weekdays"

# Service names
SERVICE_SET_PRIORITIES = "set_priorities"
SERVICE_RECALCULATE_PLAN = "recalculate_plan"
SERVICE_CAPACITY_STEP = "capacity_step"
SERVICE_RESET_SHADOW = "reset_shadow_evaluation"
SERVICE_BOOKING_RELEASE = "booking_release"   # 2.25.6: hand Mode / times back to the booking calendar
SERVICE_CLEAR_TIME = "clear_time"          # 2.20.1: clear arrival / departure (datetime entities cannot be emptied)
SERVICE_SET_HOME_OFFICE = "set_home_office"
SERVICE_EV_MANUAL = "ev_manual"
SERVICE_THERMAL_MODEL = "thermal_model"
SERVICE_TEST_NOTIFICATION = "test_notification"
SERVICE_HOTWATER_MODEL = "hotwater_model"
SERVICE_APPLIANCE_PROGRAM = "appliance_program"
SERVICE_APPLIANCE_START = "appliance_start"        # 2.31.0: start a dishwasher / washer now or later
SERVICE_APPLIANCE_COMMAND = "appliance_command"    # stop | pause | resume
SERVICE_APPLIANCE_BUTTON = "appliance_button"      # save | delete a start button on the card

# Config keys - household appliance (read only)
CONF_APPLIANCE_DEVICE = "appliance_device"          # HA device (e.g. Home Connect Alt) – roles auto-detected
CONF_APPL_MAY_PAUSE = "appliance_may_pause"           # 2.31.0: the limiters may pause a running program
CONF_APPL_DEFAULT_KWH = "appliance_default_kwh"
CONF_APPL_DEFAULT_H = "appliance_default_duration_h"
CONF_SA_RUN_KWH = "simple_run_kwh"                   # simple appliance: energy per run
CONF_SA_RUNS_PER_DAY = "simple_runs_per_day"         # simple appliance: expected runs per day
CONF_SA_STATE_ENTITY = "simple_state_entity"         # optional: on while it runs (switch/plug/binary sensor)
SA_SHORT_RUN_H = 1.0          # runs up to this long are "short": no reaction in the hour projection
SA_RUNNING_FRACTION = 0.3     # running when the power sensor shows > 30 % of the power per run
CONF_APPL_RUNNING_STATES = "appliance_running_states"   # extra state values meaning "running" (comma list)
CONF_APPL_DELAYED_STATES = "appliance_delayed_states"   # extra state values meaning "delayed start"
APPLIANCE_ROLE_CONF = {   # role -> config key (explicit choice overrides auto-detection)
    "operation_state": "appl_operation_state",
    "active_program": "appl_active_program",
    "selected_program": "appl_selected_program",
    "temperature": "appl_temperature",
    "start_in": "appl_start_in",
    "finish_at": "appl_finish_at",
    "remaining": "appl_remaining",
    "progress": "appl_progress",
}

TEMP_OFFSET_MAX = 2.5      # ± correction of a heating device's temperatures (2.15.0)

# 2.25.4: Mode / Occupancy on the panel (Settings → General → Appearance; the same for every user):
# the header menus, and buttons on the Overview (a Mode / Occupancy button group replaces its header menu
# on every page since 2.25.5). E.g. a cabin: Mode only, Occupancy left to the schedule.
PANEL_UI_DEFAULTS: dict[str, bool] = {
    "head_mode": True, "head_occupancy": True, "ov_mode": False, "ov_occupancy": False,
    "head_priority": True, "ov_priority": False,          # 2.29.1
}


def residence_type(cfg: dict) -> str:
    """2.26.0: the chosen residence type; not set = part-time when a booking calendar is used, else primary."""
    value = cfg.get(CONF_RESIDENCE_TYPE)
    if value in RESIDENCE_LABELS:
        return value
    return RESIDENCE_PART_TIME if cfg.get(CONF_BOOKING_CALENDAR) else RESIDENCE_PRIMARY


OCCUPANCY_LABELS: dict[str, str] = {
    "home_awake": "Home and awake",
    "sleep": "Sleeping",
    "away_work": "Away",
}

SHADOW_MODEL_LABELS: dict[str, str] = {
    "off": "Off",
    "spot_support": "Spot + electricity support",
    "spot": "Spot",
}


def phase_pair_conductors(pair: PhasePair | str) -> tuple[str, str]:
    """Return the two phase conductor names ('L1', 'L2', 'L3') for a 230V IT pair."""
    p = PhasePair(pair)
    if p == PhasePair.L1_L2:
        return ("L1", "L2")
    if p == PhasePair.L2_L3:
        return ("L2", "L3")
    return ("L1", "L3")


def power_kw_to_it_phase_amps(power_kw: float, voltage: float = NOMINAL_VOLTAGE_IT) -> float:
    """Convert active power (kW) to line current (A) on each conductor of a 230V IT pair."""
    if power_kw <= 0.0:
        return 0.0
    return (power_kw * 1000.0) / voltage


def it_phase_amps_to_power_kw(amps: float, voltage: float = NOMINAL_VOLTAGE_IT) -> float:
    """Convert line current (A) on a 230V IT phase pair to active power (kW)."""
    if amps <= 0.0:
        return 0.0
    return (amps * voltage) / 1000.0


@dataclass
class DeviceAllocation:
    """Real-time distribution decision for a single controllable device."""
    entry_id: str
    allowed_kw: float
    allowed_amps: float
    status: DistStatus
    is_lent_capacity: bool = False
    setpoint_override_c: float | None = None
    reason: str = ""
    lent_kw: float = 0.0          # part of the grant that is lent to other devices right now
