"""DataUpdateCoordinator orchestrating the four execution loops of Power Controller (v2.2).

Loop 1  price & tariff engine      – hourly rollover, on new Nord Pool data, on setting changes
Loop 2  72h LP planner             – every hour at :59, on any user change (executor thread)
Loop 3  real-time distribution     – every 10 s + on grid sensor events; ALL actuation happens
                                     here, rate limited by anti-cycling timers (forced shedding
                                     bypasses them when an overrun is imminent)
Loop 4  slow learning              – every 60 s: RLS thermal calibration, legionella tracking
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    PANEL_UI_DEFAULTS,
    CONF_ACTIVE_POWER_SENSOR,
    CONF_COMFORT_TEMP_ENTITY,
    CONF_CURRENT_L1_SENSOR,
    CONF_GRID_SYSTEM,
    GRID_IT_1PH,
    RESIDENCE_PART_TIME,
    residence_type,
    CONF_CURRENT_L2_SENSOR,
    CONF_CURRENT_L3_SENSOR,
    CONF_COMFORT_DURING,
    CONF_ROOM_TYPE,
    CONF_DAILY_QUOTA_HOURS,
    CONF_DEVICE_TYPE,
    CONF_ECO_TEMP_ENTITY,
    CONF_ENABLE_PI_GOVERNOR,
    CONF_HEATER_KIND,
    HEATER_ON_OFF,
    HVAC_ACTION_MAX_AGE_S,
    HOTWATER_SAFE_MODE_S,
    COMMIT_GRACE_COMMANDS,
    COMMIT_GRACE_S,
    HOTWATER_SENSOR_WARN_S,
    CONF_AIR_TEMP_SENSOR,
    CONF_FLOOR_SENSOR_MODE,
    FLOOR_DEFAULT_AIR_C,
    FLOOR_LEARN_MIN_DELTA_C,
    DEVICE_DEAD_S,
    ROOM_TEMP_SILENT_S,
    CONF_EV_AVAILABILITY_SWITCH,
    CONF_EV_BATTERY_KWH,
    CONF_EV_CHARGE_SWITCH,
    CONF_EV_CONNECTED_SENSOR,
    CONF_EV_CONN_ID,
    CONF_EV_MIN_CURRENT_A,
    CONF_EV_SOC_SENSOR,
    CONF_EV_TARGET_SOC_ENTITY,
    CONF_EV_STATUS_SENSOR,
    CONF_EV_OFFERED_SENSOR,
    CONF_EV_SESSION_ENERGY_SENSOR,
    CONF_EV_CAR_LIMIT_ENTITY,
    CONF_EV_CURRENT_SENSOR,
    CONF_APPLIANCE_DEVICE,
    CONF_APPL_DEFAULT_KWH,
    CONF_APPL_MAY_PAUSE,
    CONF_APPL_DEFAULT_H,
    CONF_SA_RUN_KWH,
    CONF_SA_RUNS_PER_DAY,
    CONF_SA_STATE_ENTITY,
    READ_ONLY_TYPES,
    SA_RUNNING_FRACTION,
    TEMP_OFFSET_MAX,
    SA_SHORT_RUN_H,
    CONF_APPL_RUNNING_STATES,
    CONF_APPL_DELAYED_STATES,
    APPLIANCE_ROLE_CONF,
    EV_STATUS_TEXT,
    CONF_EV_TRANSACTION_SENSOR,
    CONF_EV_OUTDOOR_SENSOR,
    CONF_EV_LOCATION,
    CONF_EV_PREHEAT_CALENDAR,
    CONF_EV_TIMER_SWITCH,
    CONF_EV_TIMER_START,
    CONF_EV_TIMER_STOP,
    CONF_EV_CLIMATE_ENTITY,
    CONF_EV_CLIMATE_REQUEST,
    CONF_EV_CLIMATE_LEFT,
    CONF_EXTERNAL_LIMIT_SENSOR,
    CONF_HOUR_ENERGY_SENSOR,
    CONF_NOTIFY_QUIET_END,
    CONF_NOTIFY_QUIET_START,
    CONF_NOTIFY_SERVICE,
    CONF_HEATING_COEFFICIENT,
    CONF_INSULATION_CLASS,
    CONF_MIN_TEMP_ENTITY,
    CONF_MONTHLY_ENERGY_SENSOR,
    CONF_NOMINAL_CURRENT_A,
    CONF_NOMINAL_POWER_KW,
    CONF_NOMINAL_TEMP_ENTITY,
    CONF_NORDPOOL_SENSOR,
    CONF_OOT_TEMP_ENTITY,
    CONF_OUTDOOR_TEMP_SENSOR,
    CONF_PHASE_PAIR,
    CONF_POWER_SENSOR,
    CONF_ROOM_TEMP_SENSOR,
    CONF_SCHEDULE_ENTITY,
    CONF_SENSOR_TIMEOUT_S,
    CONF_TANK_VOLUME_L,
    CONF_TARGET_ENTITY,
    CONF_WATER_TEMP_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_WINDOW_SENSOR,
    CONF_OPERATOR_STATISTIC,
    CONF_WORKDAY_SENSOR,
    CONF_PRESENCE_ENTITY,
    CONF_BOOKING_CALENDAR,
    CONF_BOOKING_ECO_GAP_H,
    CONF_BOOKING_ALLDAY_ARRIVAL,
    CONF_BOOKING_ALLDAY_DEPARTURE,
    CONF_PIPE_TEMP_SENSOR,
    CONF_PIPE_OUTDOOR_SENSOR,
    CONF_PIPE_ON_C,
    CONF_PIPE_OFF_C,
    CONF_PIPE_CRITICAL_C,
    CONF_PIPE_HOURS_TABLE,
    CONF_PIPE_WIND_FACTOR,
    CONF_PIPE_MAX_SWITCH_HOUR,
    CONF_PIPE_MAX_SWITCH_DAY,
    CONF_STATUS_NAME,
    CONF_SPOT_FORECAST_ENTITY,
    CONF_CONTROL_HVAC_MODE,
    CONF_CONTROL_FAN_MODE,
    CONF_ZONE_AREA_M2,
    CONF_ZONE_NAME,
    CONF_ZONE_ID,
    DOMAIN,
    VERSION,
    OA_CONF_MAP,
    DeviceAllocation,
    DeviceType,
    DistStatus,
    ENTRY_TYPE_DEVICE,
    ENTRY_TYPE_HUB,
    ENTRY_TYPE_ZONE,
    GridMode,
    CONF_LEGIONELLA_HOLD_MIN,
    CONF_LEGIONELLA_TEMP_C,
    CONF_OTHER_HEAT,
    EVENT_COMMAND,
    HOTWATER_LEGIONELLA_C,
    HOTWATER_LEGIONELLA_HOLD_MIN,
    HOTWATER_LEGIONELLA_INTERVAL_DAYS,
    HOTWATER_LEGIONELLA_WARN_DAYS,
    InsulationClass,
    MIN_EV_PAUSE_SECONDS,
    EV_PAUSE_VERIFY_S,
    EV_PAUSE_VERIFY_URGENT_S,
    EV_PAUSE_FRESH_S,
    PLAN_NEXT_HOUR_MIN,
    EV_FINISH_H,
    EV_FINISH_CAR_PAUSE_S,
    EV_HOUSE_AVG_S,
    EV_RESUME_MARGIN_A,
    EV_START_MAX_TRIES,
    EV_START_RETRY_S,
    MIN_OCPP_COMMAND_INTERVAL_S,
    MIN_HOTWATER_RELAY_SECONDS,
    MIN_RELAY_SWITCH_SECONDS,
    PIPE_LIMITER_PAUSE_S,
    PIPE_MIN_SWITCH_S,
    RELAY_BACKOFF_S,
    RELAY_FOREIGN_MAX,
    RELAY_FOREIGN_WINDOW_S,
    PLANNING_HORIZON_HOURS,
    PhasePair,
    PriceModel,
    PriorityProfile,
    SENSOR_STALE_DEFAULT_S,
    SAFE_MODE_LATCH_S,
    STARTUP_GRACE_S,
    phase_pair_conductors,
    power_kw_to_it_phase_amps,
)
from .distributor import PowerDistributor
from .limiters import GridAndTariffLimiters
from .overload import OAParams
from .planner import EnergyPlanner, PlanResult, aggregate_hourly
from . import booking, pipe_heating, zone_doors
from .floor_heat import FloorModel
from .actuation import (
    ControlSettings,
    ev_min_soc_deadline,
    climate_valid_temp,
    ocpp_charge_rate_data,
    ev_pause_ignored,
    parse_transaction_id,
    should_send_command,
)
from .grid_tariff import (
    PERIOD_EDIT_ERRORS,
    GridTariffSchedule,
    add_period,
    add_version,
    delete_period,
    delete_version,
    edit_period,
    edit_version,
    move_period,
    version_status,
    version_valid_to,
)
from .price_engine import EnergyPriceEngine, PriceSeries72h, build_workday_mask, is_norwegian_workday
from .climate_modes import (
    DEFAULT_FAN_MODE, DEFAULT_HVAC_MODE, SHORTFALL_MINUTES, describe as describe_modes, deviations as mode_deviations,
    normal_modes,
)
from .card_model import EV_CHECK_DELAY_S, ev_checks, next_action, plan_index, plan_window, ui_status, value_at
from .energy_meter import ClosedHour, HourEnergyTracker, check_hour, max_hour_kwh_for_fuse, rebuild_month
from . import ev_car
from .meter_watch import MeterWatch, hour_key
from .spot_forecast import external_prices
from .report import BENCHMARK_SOURCES, CATEGORY_BY_TYPE, ConsumptionLedger
from .heat_pump import CopCurve, heat_per_kw
from .step_advice import evaluate as evaluate_step, plan_cost
from .price_lists import PRICE_LIST_FIELDS, PriceListSchedule
from .presence import PRESENCE_SELECTORS, SOURCE_SCHEDULE, PresenceSettings, schedule_select_state
from .notifier import (
    ACTION_ACCEPT_ADVICE,
    ACTION_ACCEPT_STEP,
    ACTION_ACK,
    ACTION_HOUR_OK,
    ACTION_HOUR_WRONG,
    ACTION_IGNORE,
    ACTION_PRIORITY_NOW,
    NotifySettings,
    Notifier,
    parse_hhmm,
)
from .occupancy import (
    OCC_SELECT_OPTIONS,
    ROOM_AWAKE,
    ROOM_BEDROOM,
    ROOM_FOLLOW,
    ROOM_LIVING,
    ROOM_SLEEPING,
    ROOM_STATES,
    OVERRIDE_HOURS,
    STATE_AWAY_WORK,
    STATE_HOME,
    STATE_SLEEP,
    WEEKDAY_KEYS,
    OccupancyProfile,
    apply_room_state,
    apply_selector,
    comfort_lead_minutes,
    update_warmup_margin,
    effective_state,
    room_comfort_mask,
    room_effective_state,
)
from .hotwater_model import HotWaterModel
from .appliance_actions import ApplianceActions
from .appliance_control import Ent
from .appliance_limiter import ApplianceLimiter
from .appliance_model import (
    ApplianceModel, classify as appl_classify, detect_roles, parse_duration_h, parse_timestamp, pretty_state, program_key, split_key,
)
from .shadow import ShadowEvaluator
from .status_text import build_status, nn_name
from .arrival import NIGHT_COMFORT_H, LeadCurve
from .external_heat import EMPTY_AFTER_H, OTHER_HEAT_EMPTY, OTHER_HEAT_NONE, OTHER_HEAT_PAUSE, ExternalHeatWatch
from .schedules import ERRORS as SCHEDULE_ERRORS, ScheduleStore
from .storage import PowerControllerStore
from .thermodynamics import ThermalZoneModel, seed_floor_parameters, seed_thermal_parameters

_LOGGER = logging.getLogger(__name__)

# price-engine attributes persisted as user settings (edited through number/select entities)
STEP_ADVICE_HOUR = 14      # 2.19.0: the step advice is checked once a day from this hour (prices are known)
PRICE_SETTINGS = (
    "norgespris_nok", "norgespris_volume_kwh", "support_threshold_nok", "support_rate",
    "support_volume_kwh", "supplier_markup_nok", "vat_percent",
    "baseload_24h_kw", "baseload_daytime_kw",
)
EV_ACTIVE_STATES = {"on", "charging", "suspendedev", "suspendedevse", "preparing", "finishing", "occupied", "connected"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class PowerControllerCoordinator(ApplianceActions, ApplianceLimiter, DataUpdateCoordinator[dict[str, Any]]):
    """Central HEMS coordinator."""

    def __init__(self, hass: HomeAssistant, hub_entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=10))
        self.hub_entry = hub_entry
        self.store = PowerControllerStore(hass)
        # 2.24.0: decision log (plan vs. distribution vs. reality, per minute) for evaluations
        from .decision_log import DecisionLog
        cfg = getattr(hass, "config", None)
        self.decision_log = DecisionLog(cfg.path() if cfg is not None else None, days=14)
        self._log_flush_min: str | None = None

        self.price_engine = EnergyPriceEngine()
        self.limiters = GridAndTariffLimiters()
        self.planner = EnergyPlanner()
        # shadow evaluation (never actuates): what would a spot-price customer have paid?
        self.shadow = ShadowEvaluator()
        self.shadow_planner = EnergyPlanner()
        self.shadow_plans: dict[str, list[float | None]] = {}
        self.shadow_plan_start: datetime | None = None
        # 2.20.0: consumption report and benchmark (reference run that ignores prices)
        self.consumption = ConsumptionLedger()
        self._consumption_backfill_days = 0
        self.reference = ShadowEvaluator()
        self.reference.same_capacity = False
        self.reference_planner = EnergyPlanner()
        self.reference_plans: dict[str, list[float | None]] = {}
        self.reference_plan_start: datetime | None = None
        self._ref_hour_plan: dict[str, float | None] | None = None
        self._ref_hour_ts: datetime | None = None
        # 2.17.2: the shadow plan for the running hour, taken when the hour started
        self._shadow_hour_plan: dict[str, float | None] | None = None
        self._shadow_hour_ts: datetime | None = None
        self._hour_dev_kwh: dict[str, float] = {}
        self.distributor = PowerDistributor()

        self.zones: dict[str, ThermalZoneModel] = {}
        self.tanks: dict[str, HotWaterModel] = {}      # learned hot-water tank models per device
        self.appliances: dict[str, ApplianceModel] = {}  # program energy registers per appliance
        self._appl_roles: dict[str, dict[str, str]] = {}
        self._appl_controls: dict[str, tuple] = {}       # 2.31.0: eid -> (HA device, read at, Control)
        self._appl_names: dict[str, dict[str, str]] = {}  # integration -> its translations
        self._appl_busy: set[str] = set()                # commands are being sent
        self._appl_offline: dict[str, datetime] = {}     # the machine has not answered since
        # the limiter's pauses (appliance_limiter.py): programs it can pause now -> what they need from the hour (kW)
        self._appl_rate: dict[str, float] = {}
        self._appl_short: dict[str, datetime] = {}       # no room for the program since
        self._appl_rest: dict[str, float] = {}           # the time left (h) while it ran
        self._appl_est: dict[str, float] = {}            # no power sensor: what the program may draw (kW)
        self._appl_house_kw = 0.0                        # the load of the house without the controlled devices
        self._appl_door: dict[str, datetime] = {}        # the door was opened during the limiter's pause
        self._appl_last: dict[str, tuple] = {}
        self.zone_cfg: dict[str, dict] = {}            # name, area, insulation, window sensor
        self._zones_without_seed: set[str] = set()
        self.zone_windows: dict[str, list[str]] = {}
        # 2.23.0: doors between two zones [{"sensor", "zones": [a, b]}] (panel: Settings → Learned models)
        self.inner_doors: list[dict] = []
        self.panel_ui: dict[str, bool] = dict(PANEL_UI_DEFAULTS)       # 2.25.4: Mode / Occupancy on the panel
        self.eco_hold_off: set[str] = set()          # outdoor sensors that never trigger the eco hold (airing)
        self._window_hold_dev: dict[str, bool] = {}
        self._governor_pause: dict[str, str | None] = {}      # 2.30.3: "window" / "limit" / "sensor" while not in use
        self.device_entries: dict[str, ConfigEntry] = {}

        # user/runtime state (persisted)
        self.mode: GridMode = GridMode.HOME
        self.priority_profile: PriorityProfile = PriorityProfile.NORMAL
        self.priority_off: list[str] = []             # 2.29.2: priority profiles that cannot be chosen
        # expected home/awake times and home-office days (drives comfort when not out of town)
        self.occupancy = OccupancyProfile()
        self.occupancy.ensure_house_week()           # 2.15.0: a fresh install starts with a house schedule
        self.occ_hour_states: list[set[str]] = []
        self.occ_start: datetime | None = None
        # current situation from the Occupancy select (set by the user/an automation);
        # None until first set -> initialised from the schedule at start-up
        self.occupancy_selected: str | None = None
        self.room_state: dict[str, dict[str, str]] = {}
        self.temp_offset: dict[str, float] = {}      # eid -> ± correction °C, reset at sleep (2.15.0)
        self._sleep_seen: dict[str, bool] = {}
        self.warmup_margin: dict[str, int] = {}      # zone -> learned extra warm-up minutes (2.15.0)
        self._warmup_seen: dict[str, str] = {}       # zone -> comfort start already evaluated (iso hour)
        self.floor_models: dict[str, FloorModel] = {}        # 2.30.1: floors in a room with other heaters
        self._floor_tick: dict[str, datetime] = {}
        self._sched_masks: dict[str, list[bool]] = {}        # 2.30.1: schedule helpers as read for the last plan
        self._comfort_series: dict[str, tuple[datetime, list[bool]]] = {}   # eid -> (start, comfort per hour)
        self.ev_tx_cache: dict[str, int] = {}        # eid -> last valid transaction id of this plug-in (2.15.0)
        self.schedules = ScheduleStore()                  # own schedules (2.14.0)
        self._sa_started: dict[str, datetime] = {}       # simple appliance -> start of the run in progress   # bedroom -> {"state", "since"} (own sleep selector)
        # plan vs. actual per finished hour (7 days)
        self.plan_history: list[dict] = []
        self.arrival_time: datetime | None = None
        # 2.29.0
        self.away_since: datetime | None = None              # when Mode left Home (None = unknown / long ago)
        self.arrived_at: datetime | None = None              # last automatic arrival (comfort during sleeping hours)
        self._mode_seen: GridMode | None = None
        self.auto_mode: dict[str, str] | None = None         # last automatic mode change {ts, text}
        self._tank_stop: dict[str, float] = {}               # 2.30.1: °C where a tank's own thermostat stops
        self.arriving_auto = False                           # 2.30.1: Arriving was set by Power Controller itself
        self.external_heat: dict[str, ExternalHeatWatch] = {}
        self._lasting_since: dict[str, datetime] = {}        # condition -> true since
        self._target_problems: dict[str, str] = {}           # device or zone -> 'cold' | 'dead' (status text)
        self.departure_time: datetime | None = None
        # 2.25.0: booking calendar (None = not read yet / no calendar -> Mode / Arrival / Departure as before)
        self.booking_blocks: list[booking.Block] | None = None
        self.booking_error: str | None = None
        self.booking_override = False          # Mode / times changed by hand – until the next booking boundary
        self._booking_sig: tuple | None = None
        self._booking_fetch_ts: datetime | None = None
        # 2.25.0: pipe heating cables
        self.wind_72h: list[float] = []
        self._forecast_ok = False                     # 2.29.3: the weather entity gave an hourly forecast
        self._outdoor_missing: set[str] = set()       # entities without a temperature when the plan was made
        self._outdoor_last: float | None = None       # the last outdoor temperature seen
        self._plan_outdoor: list[float] = []
        self.pipe_quarters: dict[str, list[bool]] = {}
        self._pipe_switch_ts: dict[str, list[datetime]] = {}
        self._pipe_want: dict[str, bool] = {}
        self._pipe_crit_since: dict[str, datetime] = {}
        self._pipe_held: dict[str, str] = {}
        # 2.30.1: cables without a pipe thermometer – hours of heat owed (see pipe_heating.owed_after)
        self._pipe_owed: dict[str, float] = {}
        self._pipe_tick: dict[str, datetime] = {}
        self._pipe_on_since: dict[str, datetime] = {}
        self._pipe_behind_since: dict[str, datetime] = {}
        # 2.30.2: cut by the limiter within a block: (since, hours the block had heated); its switchings, not counted
        self._pipe_cut: dict[str, tuple[datetime, float]] = {}
        self._pipe_limiter_ts: dict[str, list[datetime]] = {}
        self.committed: dict[str, bool] = {}
        self.priority_now: dict[str, bool] = {}
        self.plan_priority: dict[str, int] = {}
        self.dist_priority: dict[str, int] = {}
        self.target_soc: dict[str, float] = {}
        self.finish_by: dict[str, datetime | None] = {}
        self.runtime_hours: dict[str, float] = {}

        # outputs
        self.price_series: PriceSeries72h | None = None
        self.plan_result: PlanResult = PlanResult()
        self.plans_72h: dict[str, list[float | None]] = {}
        self.total_plan_72h: list[float] = [0.0] * PLANNING_HORIZON_HOURS
        self.baseload_72h: list[float] = [0.0] * PLANNING_HORIZON_HOURS
        # 2.23.0: the baseload the last plan was made with, aligned with plan_start. baseload_72h is
        # rebuilt at every hour rollover (starting at the new hour) while the plan keeps its start
        # until the next replan – charts and plan history used it one hour shifted.
        self.plan_baseload_72h: list[float] = [0.0] * PLANNING_HORIZON_HOURS
        self.allocations: dict[str, DeviceAllocation] = {}
        self.commanded_setpoint: dict[str, float] = {}

        self.grid_power_kw: float = 0.0
        self.phase_currents: dict[str, float] = {"L1": 0.0, "L2": 0.0, "L3": 0.0}
        self.limit_now_kw: float = 5.0
        self.hour_allowance_kwh: float = 4.85
        self.p_avg_60m_kw: float = 0.0
        self.energy_this_hour_kwh: float = 0.0
        self.hour_energy_source: str = "integrated"
        self.energy_projected_kwh: float = 0.0
        self.short_run_kw: float = 0.0                 # part of grid power that is a short known run
        self.warning_active: bool = False
        self.safe_mode_active: bool = False
        self.safe_mode_sensor_ok: bool = True
        self.startup_wait: bool = False
        self._started_at: datetime = dt_util.now()
        self._committed_at: dict[str, datetime] = {}   # when a device was last set to Committed
        self._grace_cmds: dict[str, int] = {}          # commands sent in the commit grace period
        self._grid_seen_ok: bool = False
        self._grid_missing_since: datetime | None = None
        self._safe_mode_hour: str | None = None
        self._safe_mode_since: datetime | None = None
        self.last_plan_ts: datetime | None = None
        self.plan_start: datetime | None = None   # timestamp of index 0 in plans_72h
        # 2.24.1: baseload / prices / 15-min spot aligned with the plan being made (see the planner)
        self._plan_base: list[float] = []
        self._plan_series: PriceSeries72h | None = None
        self._plan_sq: list = []
        # 15-minute plan (kW per slot) used by the real-time loop; plans_72h is the hourly view
        self.plans_15m: dict[str, list[float | None]] = {}
        self.plan_slots: PlanResult = PlanResult()
        self.plan_spp: int = 4
        self._spot_quarters: list[float | None] = []
        # command patience & EV options (persisted)
        self.control = ControlSettings()
        self.ev_deadline_enabled: dict[str, bool] = {}
        self.ev_min_soc_enabled: dict[str, bool] = {}
        self.ev_min_soc: dict[str, float] = {}
        self.ev_session_start: dict[str, datetime | None] = {}
        self.ev_min_since: dict[str, datetime | None] = {}
        self._ev_was_connected: dict[str, bool] = {}
        # status vs. measurement disagreements per EV (shown on the card after EV_CHECK_DELAY_S)
        self.ev_warnings: dict[str, dict[str, str]] = {}
        self._ev_check_since: dict[str, dict[str, datetime]] = {}
        self._entity_cache: dict[tuple[str, str], str | None] = {}

        # trackers
        self._hour_key: str | None = None
        self._hour_start_meter_kwh: float | None = None
        self._last_fast_ts: datetime | None = None
        self._last_ev_target_a: dict[str, int] = {}
        self._last_ocpp_cmd_ts: dict[str, datetime] = {}
        self._last_ev_cmd_kind: dict[str, str] = {}
        self._ev_last_action: dict[str, str] = {}
        self._last_switch_ts: dict[str, datetime] = {}
        self._last_zone_sample: dict[str, tuple[datetime, float]] = {}
        self.cop_tables: dict[str, list] = {}            # 2.30.0: COP table per heater the zone model learned with
        self.zone_sensors: dict[str, list[str]] = {}     # 2.21.1: room thermometers the zone model learned from
        self._zone_power_acc: dict[str, list] = {}       # 2.22.0: zone -> [sum kW, readings, any assumed]
        self._legionella_high_minutes: dict[str, float] = {}
        self._day_energy_kwh: dict[str, float] = {}
        self._day_runtime_h: dict[str, float] = {}
        self._day_key: str = ""
        self._last_tomorrow_len: int = -1
        self._planner_running = False
        self._tariff_version_id: str | None = None
        self._unsubs: list[Any] = []
        self._grid_unsubs: list[Any] = []
        # hourly energy (integrated grid power or hourly utility-meter sensor) and notifications
        self.hour_meter = HourEnergyTracker()
        self.month_source: dict = {"source": "live"}
        self.operator_diffs: list[dict] = []        # 2.23.0: hours where the meter differed from the grid operator
        # hours measured by Power Controller itself this month (trusted for the capacity charge)
        self.own_hours: dict[str, float] = {}
        # 2.27.0: hours touched by a meter outage – the total meter, the hourly sensor, the grid power
        self.meter_watch = {"total": MeterWatch(cumulative=True), "hour": MeterWatch(), "power": MeterWatch()}
        self.own_uncertain: set[str] = set()        # own hours measured during an outage (hour_key)
        self.hour_checks: list[dict] = []           # high hours after an outage: waiting / answered
        self.hour_decisions: dict[str, dict] = {}   # hour -> {"decision", "kwh", "ts"}
        self.notifier = Notifier()
        self._setpoint_mismatch_since: dict[str, datetime] = {}
        self.last_call_error: str | None = None
        self._climate_error: dict[str, str] = {}
        self.on_off_correction_kw = 0.0
        self.notify_receivers: list[dict] = []                # 2.15.0: chosen on the panel
        self._notify_migrated = False
        self.presence = PresenceSettings()                    # 2.15.2: input_text -> Mode / Occupancy
        self._occ_sched_last: str | None = None              # 2.25.0: last scheduled state followed
        self.presence_last: dict[str, Any] | None = None
        self._temp_sig: tuple | None = None                   # temperature settings signature (2.15.0)
        self._temp_changed_at: datetime | None = None
        self._user_change_ts: datetime | None = None         # occupancy / bedroom / mode changed (2.14.5)             # eid -> "HH:MM error" of the last rejected setpoint
        self._ocpp_rejected: dict[str, datetime] = {}
        self._ev_pause_since: dict[str, datetime] = {}        # 2.23.0: 0 A sent, pause being checked
        self._ev_car_pause_since: dict[str, datetime] = {}    # 2.23.3: car paused itself (SuspendedEV) while finishing
        self._ev_warm_ts: dict[str, datetime] = {}            # 2.24.0: last time the battery was warm (plug-in / charging)
        self.uncontrolled_kw = 0.0        # 2.26.0: the rest of the house (not committed), averaged
        self._ev_house_hist: dict[str, list] = {}             # 2.24.0: (time, house load without the EV) for the average
        self._ev_events: dict[str, list] = {}                 # 2.24.0: last starts / pauses / resumes with the reason
        self._ev_pause_failed: dict[str, tuple[datetime, str]] = {}   # Charge Control switched off as last resort
        # 2.28.0: the car's own data
        self.ev_ready_times: dict[str, list[datetime]] = {}   # preheating calendar: the car must be warm
        self._ev_cal_ts: dict[str, datetime] = {}
        self._ev_timer_last: dict[str, tuple[int, int] | None] = {}
        self._ev_preheat_since: dict[str, datetime] = {}
        self._ev_preheat_acc: dict[str, list[float]] = {}     # running preheating: [kWh, seconds]
        self.ev_preheat_learned: dict[str, list] = {}         # measured preheatings: [°C, kW]
        self._ev_plan_sig: dict[str, tuple] = {}              # the car's data the plan was made with
        self.ev_manual_a: dict[str, int] = {}                 # current for manual start/resume while uncommitted
        # 2.18.0: heater mode / fan – too cold since, last nightly reset (date), last set-back (ts, text)
        self._mode_short_since: dict[str, datetime] = {}
        self._outdoor_day: tuple[Any, float, int] = (None, 0.0, 0)
        # 2.19.0: is the next capacity step worth it? (checked once a day from 14:00)
        self.advice_planner = EnergyPlanner()
        self.step_advice: dict[str, Any] | None = None
        self._step_advice_history: list[float] = []
        self._step_advice_day: str = ""
        self._step_advice_force = False   # 2.19.0: running daily outdoor mean
        self._mode_reset_day: dict[str, str] = {}
        self._mode_restored: dict[str, tuple[datetime, str]] = {}
        # EV start sequence (2.14.2): Charge Control on -> wait for the session -> then the current
        self._ev_start: dict[str, dict[str, Any]] = {}      # eid -> {"since", "last_try", "tries"}
        self._ev_start_failed: dict[str, datetime] = {}
        # relay guard (2.22.2): what Power Controller last set, changes made by others, back-off
        self._relay_cmd: dict[str, tuple[str, datetime]] = {}
        self._relay_foreign: dict[str, list[datetime]] = {}
        self._relay_backoff: dict[str, datetime] = {}
        self._plan_failed = False

    # ------------------------------------------------------------------
    # Setup / persistence
    # ------------------------------------------------------------------
    def _hub_cfg(self) -> dict[str, Any]:
        return {**self.hub_entry.data, **self.hub_entry.options}

    # ------------------------------------------------------------------ grid system (2.25.0)
    @property
    def single_phase(self) -> bool:
        """Single-phase 230 V IT: one conductor pair L1-L2, no L3."""
        return self._hub_cfg().get(CONF_GRID_SYSTEM) == GRID_IT_1PH

    def phases_used(self) -> list[str]:
        return ["L1", "L2"] if self.single_phase else ["L1", "L2", "L3"]

    def device_phase_pair(self, d: dict) -> PhasePair:
        """A device's conductor pair; with a single-phase supply always L1-L2."""
        if self.single_phase:
            return PhasePair.L1_L2
        return d.get(CONF_PHASE_PAIR, PhasePair.L1_L2)

    def read_phase_currents(self, timeout: int | None) -> dict[str, float]:
        """Phase currents (A). Single-phase IT: both conductors carry the same current – L2 is the L1
        reading when no L2 sensor is configured; L3 does not exist (0)."""
        cfg = self._hub_cfg()
        l1 = self._read_float(cfg.get(CONF_CURRENT_L1_SENSOR), max_age_s=timeout) or 0.0
        if self.single_phase:
            l2 = self._read_float(cfg.get(CONF_CURRENT_L2_SENSOR), max_age_s=timeout) if cfg.get(CONF_CURRENT_L2_SENSOR) else None
            return {"L1": l1, "L2": l2 if l2 is not None else l1, "L3": 0.0}
        return {"L1": l1,
                "L2": self._read_float(cfg.get(CONF_CURRENT_L2_SENSOR), max_age_s=timeout) or 0.0,
                "L3": self._read_float(cfg.get(CONF_CURRENT_L3_SENSOR), max_age_s=timeout) or 0.0}

    async def async_initialize(self) -> None:
        saved = await self.store.async_load()
        now = dt_util.now()

        if saved.get("current_month") == now.strftime("%Y-%m"):
            self.price_engine.monthly_energy_kwh = float(saved.get("monthly_energy_kwh", 0.0))
            self.price_engine.monthly_cost_nok = float(saved.get("monthly_cost_nok", 0.0))
            self.price_engine.daily_peaks = dict(saved.get("daily_peaks", {}))
            self.price_engine.measured_peaks = dict(saved.get("measured_peaks", {}))
            self.price_engine.peak_overrides = {k: float(v) for k, v in (saved.get("peak_overrides") or {}).items()}
            self.price_engine.apply_peak_overrides(now.strftime("%Y-%m"))
            # 2.14.0: only a step the user accepted is restored (older versions raised it by themselves)
            self.price_engine.approved_tariff_kw = float(saved.get("approved_tariff_kw", 0.0))
        self.price_engine.spot_history = dict(saved.get("spot_history", {}))
        self.price_engine.spot_forecasts = dict(saved.get("spot_forecasts", {}))
        self.price_engine.forecast_errors = dict(saved.get("forecast_errors", {}))
        self.price_engine.outdoor_history = dict(saved.get("outdoor_history", {}))
        self.shadow = ShadowEvaluator.from_dict(saved.get("shadow"))
        self.reference = ShadowEvaluator.from_dict(saved.get("reference"))
        self.reference.same_capacity = False
        self.consumption = ConsumptionLedger.from_dict(saved.get("consumption"))
        # 2.22.0: how many days back the meter statistics were read (400 before 2.22.0) – read again
        # further back once; days already in the ledger are never touched
        self._consumption_backfill_days = int(saved.get("consumption_backfill_days")
                                              or (400 if saved.get("consumption_backfilled") else 0))
        self.plan_history = list(saved.get("plan_history", []))[-168:]
        for aid, adata in saved.get("appliance_models", {}).items():
            try:
                self.appliances[aid] = ApplianceModel.from_dict(adata)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Could not restore appliance register %s", aid)
        for tid, tdata in saved.get("hotwater_models", {}).items():
            try:
                self.tanks[tid] = HotWaterModel.from_dict(tdata)
            except Exception:  # noqa: BLE001
                _LOGGER.warning("Could not restore hot-water model %s", tid)
        for zid, zdata in saved.get("thermal_zones", {}).items():
            self.zones[zid] = ThermalZoneModel.from_dict(zdata)
            if zdata.get("seed_alpha") is None:        # stored before 2.10: seed from config below
                self._zones_without_seed.add(zid)
        self._restore_settings(saved.get("settings", {}))
        self._restore_runtime(saved.get("runtime", {}))
        self.ev_preheat_learned = {k: [list(x) for x in v] for k, v in (saved.get("ev_preheat_learned") or {}).items()}
        # stored peaks from older versions may contain lumped (implausible) hours: drop them and
        # re-derive the active step (the statistics rebuild below then gives the exact month)
        pe = self.price_engine
        limit = max_hour_kwh_for_fuse(self.limiters.internal_limit_a)
        bad = {k: v for k, v in pe.daily_peaks.items() if v > limit and k not in pe.peak_overrides}
        if bad:
            _LOGGER.warning("Dropping implausible stored daily peaks (> %.1f kWh/h): %s", limit, bad)
            pe.daily_peaks = {k: v for k, v in pe.daily_peaks.items() if v <= limit}
        pe._apply_active_step()
        pe._pending_seen_kw = pe.pending_tariff_kw   # no "new" pending step right after a restart

        hour = saved.get("hour", {})
        if hour.get("key") == now.strftime("%Y-%m-%dT%H"):
            self._hour_key = hour["key"]
            self._hour_dev_kwh = dict(hour.get("device_kwh", {}))
            self.hour_meter.restore(hour.get("tracker"), now)
        self.notifier.restore(saved.get("notifier"))
        self.own_hours = {k: float(v) for k, v in (saved.get("own_hours") or {}).items()
                          if k[:7] == now.strftime("%Y-%m")}
        for k, w in self.meter_watch.items():
            w.restore((saved.get("meter_watch") or {}).get(k))
        self.own_uncertain = {str(h) for h in saved.get("own_uncertain") or []}
        self.hour_decisions = {k: dict(v) for k, v in (saved.get("hour_decisions") or {}).items()}
        self.hour_checks = [dict(x) for x in saved.get("hour_checks") or []]
        self._prune_hour_checks(now)
        counters = saved.get("day_counters", {})
        if counters.get("day") == now.strftime("%Y-%m-%d"):
            self._day_key = counters["day"]
            self._day_energy_kwh = dict(counters.get("energy", {}))
            self._day_runtime_h = dict(counters.get("runtime", {}))

        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.entry_id != self.hub_entry.entry_id:
                self.register_subentry(entry)

        cfg = self._hub_cfg()
        self.limiters.oa.params = OAParams(**{
            key: float(cfg[conf]) for key, conf in OA_CONF_MAP.items() if cfg.get(conf) is not None
        })
        zid = cfg.get(CONF_ZONE_ID, "default_zone")
        self.zone_cfg.setdefault(zid, {"name": cfg.get(CONF_ZONE_NAME, "Main Living Zone"),
                                       "area": cfg.get(CONF_ZONE_AREA_M2, 40.0),
                                       "insulation": cfg.get(CONF_INSULATION_CLASS, InsulationClass.STANDARD),
                                       "window": window_list(cfg.get(CONF_WINDOW_SENSOR)),
                                       "other_heat": cfg.get(CONF_OTHER_HEAT) or OTHER_HEAT_NONE})
        self.zone_windows.setdefault(zid, window_list(cfg.get(CONF_WINDOW_SENSOR)))
        if zid not in self.zones:  # the hub's own initial zone
            alpha, beta = seed_thermal_parameters(
                cfg.get(CONF_ZONE_AREA_M2, 40.0), cfg.get(CONF_INSULATION_CLASS, InsulationClass.STANDARD)
            )
            self.zones[zid] = ThermalZoneModel(zone_id=zid, alpha=alpha, beta=beta)
        for z in list(self._zones_without_seed):
            seed = self.zone_seed(z)
            if seed and z in self.zones:
                self.zones[z].seed_alpha, self.zones[z].seed_beta = seed
        self._zones_without_seed.clear()

        self._unsubs += [
            # the hour is closed by the fast loop in the step that sees the new hour; this
            # trigger only makes that happen within a second of the hour change
            async_track_time_change(self.hass, self._handle_hour_tick, minute=0, second=1),
            # recorder statistics for the finished hour exist a few minutes after the hour
            async_track_time_change(self.hass, self._handle_month_reconcile, minute=6, second=0),
            async_track_time_change(self.hass, self._handle_price_check, hour=15, minute=0, second=0),
            async_track_time_change(self.hass, self._handle_scheduled_planning, minute=59, second=0),
            async_track_time_change(self.hass, self._handle_daily_price_update, hour=13, minute=5, second=0),
            async_track_interval(self.hass, self._handle_slow_loop, timedelta(seconds=60)),
        ]
        self._subscribe_hub_sensors()
        self._apply_notify_settings()
        self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._handle_notify_action))
        self._tariff_version_id = self.price_engine.tariff_version(now.date()).id
        await self.async_rebuild_month_from_statistics()
        await self.async_run_price_update()
        await self.async_run_planner()
        self.hass.async_create_task(self._async_backfill_consumption())

    def _subscribe_hub_sensors(self) -> None:
        for unsub in self._grid_unsubs:
            unsub()
        self._grid_unsubs = []
        cfg = self._hub_cfg()
        watched = [cfg.get(k) for k in (CONF_ACTIVE_POWER_SENSOR, CONF_CURRENT_L1_SENSOR, CONF_CURRENT_L2_SENSOR, CONF_CURRENT_L3_SENSOR)]
        watched = [e for e in watched if e]
        if watched:
            self._grid_unsubs.append(async_track_state_change_event(self.hass, watched, self._handle_grid_sensor_event))
        if cfg.get(CONF_PRESENCE_ENTITY):
            self._grid_unsubs.append(
                async_track_state_change_event(self.hass, [cfg[CONF_PRESENCE_ENTITY]], self._handle_presence_event)
            )
        if cfg.get(CONF_NORDPOOL_SENSOR):
            self._grid_unsubs.append(
                async_track_state_change_event(self.hass, [cfg[CONF_NORDPOOL_SENSOR]], self._handle_nordpool_event)
            )

    def _apply_notify_settings(self) -> None:
        from datetime import time as _time
        cfg = self._hub_cfg()
        legacy = (cfg.get(CONF_NOTIFY_SERVICE) or "").strip()
        if legacy and not self.notify_receivers and not self._notify_migrated:
            # 2.15.0: the single service from the integration options becomes the first receiver
            self.notify_receivers = [{"service": legacy if "." in legacy else f"notify.{legacy}", "errors_only": False}]
            self.schedule_save()
        self._notify_migrated = True
        self.notifier.settings = NotifySettings(
            receivers=[dict(r) for r in self.notify_receivers],
            quiet_start=parse_hhmm(cfg.get(CONF_NOTIFY_QUIET_START), _time(23, 0)),
            quiet_end=parse_hhmm(cfg.get(CONF_NOTIFY_QUIET_END), _time(7, 0)),
        )

    async def async_hub_reconfigured(self) -> None:
        """Hub options changed (sensors, overload, notifications): apply WITHOUT reloading."""
        cfg = self._hub_cfg()
        self.limiters.oa.params = OAParams(**{
            key: float(cfg[conf]) for key, conf in OA_CONF_MAP.items() if cfg.get(conf) is not None
        })
        self._subscribe_hub_sensors()
        self._apply_notify_settings()
        self._entity_cache.clear()
        await self.async_rebuild_month_from_statistics()
        await self.async_settings_changed()

    async def async_subentry_reconfigured(self, entry: ConfigEntry) -> None:
        """Device/zone options changed: re-read the entry and replan WITHOUT reloading – except
        when a heater's room type changed (the bedroom's Sleeping/Awake select appears/disappears)."""
        old = self.device_cfg(entry.entry_id).get(CONF_ROOM_TYPE) if entry.entry_id in self.device_entries else None
        self.register_subentry(entry)
        new = {**entry.data, **entry.options}.get(CONF_ROOM_TYPE)
        if entry.entry_id in self.device_entries and (old or ROOM_LIVING) != (new or ROOM_LIVING):
            self.room_state.pop(entry.entry_id, None)
            self.hass.async_create_task(self.hass.config_entries.async_reload(entry.entry_id))
            return
        self._entity_cache.clear()
        await self.async_settings_changed(reprice=False)

    async def async_edit_tariff_period(self, version_id: str, period_id: str, data: dict) -> None:
        """Edit name, price, days, hours and months of one grid-tariff period from the panel's
        Settings page (2.13.1). No reload: the period keeps its id, so its price entity stays."""
        errors = edit_period(self.price_engine.grid_tariff, version_id, period_id, data)
        if errors:
            raise ValueError(" ".join(PERIOD_EDIT_ERRORS.get(e, e) for e in errors))
        await self.async_settings_changed()

    # ------------------------------------------------------------------ own schedules (2.14.0)
    def schedules_payload(self) -> dict[str, Any]:
        """Schedules with their devices, and every device that can use one (Schedules page)."""
        devices = []
        for eid, entry in self.device_entries.items():
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) not in SCHEDULE_TYPES:
                continue
            own = self.schedules.assignments.get(eid)
            ha = d.get(CONF_SCHEDULE_ENTITY)
            devices.append({"entry_id": eid, "name": entry.title, "device_type": d.get(CONF_DEVICE_TYPE),
                            "schedule_id": own, "ha_schedule": ha,
                            "source": "own" if own else "ha_schedule" if ha else "occupancy"})
        today = dt_util.now().date()
        from .price_engine import norwegian_public_holidays
        hols = sorted(h for y in (today.year, today.year + 1) for h in norwegian_public_holidays(y)
                      if today <= h <= today + timedelta(days=120) and h.weekday() < 5)
        occ = self.occupancy
        return {"schedules": [{**s.to_dict(), "summary": s.summary(),
                               "devices": [e for e, sid in self.schedules.assignments.items() if sid == s.id]}
                              for s in self.schedules.schedules.values()],
                "devices": devices,
                "zone_warnings": self._zone_schedule_warnings(devices),
                "house": {"week": dict(occ.house_week), "home_office_weekdays": list(occ.home_office_weekdays),
                          "home_office_upcoming": occ.upcoming_home_office(today, self.is_workday),
                          "workday_sensor_today": self.is_workday(today),
                          "holidays": [h.isoformat() for h in hols[:5]]}}

    def _zone_schedule_warnings(self, devices: list[dict]) -> list[str]:
        """A zone is ONE room temperature: its requirement is the highest target of its devices.
        Devices in one zone that follow different schedules -> the warmest one decides."""
        by_zone: dict[str, set] = {}
        names: dict[str, list[str]] = {}
        for x in devices:
            d = self.device_cfg(x["entry_id"])
            if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HEATING:
                continue
            zid = d.get(CONF_ZONE_ID) or "default_zone"
            by_zone.setdefault(zid, set()).add(x["schedule_id"] or x["ha_schedule"] or "house")
            names.setdefault(zid, []).append(x["name"])
        out = []
        for zid, srcs in by_zone.items():
            if len(srcs) > 1:
                zname = (self.zone_cfg.get(zid) or {}).get("name") or zid
                out.append(f"{zname}: {', '.join(names[zid])} follow different schedules. They share one room "
                           "temperature, so the room is warm whenever one of them asks for comfort.")
        return out

    async def async_schedule_action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        """save (create/update) | delete | assign – from the panel's Schedules page."""
        new_id = None
        if action == "save":
            new_id, errors = self.schedules.save(data)
            if not errors and "devices" in data:
                sid = new_id
                for eid in list(self.schedules.assignments):
                    if self.schedules.assignments[eid] == sid and eid not in data["devices"]:
                        self.schedules.assign(eid, None)
                for eid in data["devices"] or []:
                    if eid in self.device_entries and self.device_cfg(eid).get(CONF_DEVICE_TYPE) in SCHEDULE_TYPES:
                        self.schedules.assign(eid, sid)
        elif action == "house":
            errors = self.occupancy.set_house_week(data.get("week") or {})
            if not errors and "home_office_weekdays" in data:
                self.occupancy.home_office_weekdays = [k for k in data["home_office_weekdays"] if k in WEEKDAY_KEYS]
        elif action == "delete":
            errors = self.schedules.delete(str(data.get("id") or ""))
        elif action == "assign":
            eid = str(data.get("device_id") or "")
            errors = ["unknown_device"] if eid not in self.device_entries else \
                self.schedules.assign(eid, data.get("schedule_id") or None)
        else:
            raise ValueError(f"Unknown action {action!r}")
        if errors:
            raise ValueError(" ".join(SCHEDULE_ERRORS.get(e, e) for e in errors))
        await self.async_settings_changed(reprice=False, immediate=action == "house")
        return {**self.schedules_payload(), "new_id": new_id}

    def _tariff_signature(self) -> tuple:
        """What the hub's tariff ENTITIES depend on: the active list, its periods and its steps."""
        v = self.price_engine.tariff_version(dt_util.now().date())
        return v.id, tuple(p.id for p in v.periods), tuple(v.step_uppers())

    async def async_tariff_action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        """Price-list editing from the Settings page (2.14.0): edit_version, add_version,
        delete_version, add_period, delete_period, move_period. Reloads the hub only when the
        active list's periods/steps (and so its entities) change; otherwise just replans."""
        sched = self.price_engine.grid_tariff
        before = self._tariff_signature()
        today = dt_util.now().date()
        vid = str(data.get("version_id") or "")
        new_id = None
        if action == "edit_version":
            errors = edit_version(sched, vid, data)
        elif action == "add_version":
            new_id, errors = add_version(sched, vid or None, data.get("name", ""), data.get("valid_from", ""))
        elif action == "delete_version":
            errors = delete_version(sched, vid, today)
        elif action == "add_period":
            new_id, errors = add_period(sched, vid)
        elif action == "delete_period":
            errors = delete_period(sched, vid, str(data.get("period_id") or ""))
        elif action == "move_period":
            errors = move_period(sched, vid, str(data.get("period_id") or ""), int(data.get("delta") or 0))
        else:
            raise ValueError(f"Unknown action {action!r}")
        if errors:
            raise ValueError(" ".join(PERIOD_EDIT_ERRORS.get(e, e) for e in errors))
        if self._tariff_signature() != before:
            await self.async_apply_grid_tariff(sched)      # rebuilds the per-period price entities
        else:
            await self.async_settings_changed()
        return {**self.tariff_editor_payload(), "new_id": new_id}

    def tariff_editor_payload(self) -> dict[str, Any]:
        """All price-list versions with their periods (for the Settings page editor)."""
        today = dt_util.now().date()
        sched = self.price_engine.grid_tariff
        active = self.price_engine.tariff_version(today)
        from .price_engine import norwegian_public_holidays
        hols = sorted(h for y in (today.year, today.year + 1) for h in norwegian_public_holidays(y)
                      if today <= h <= today + timedelta(days=180))
        return {
            "active_id": active.id,
            "next_holidays": [h.isoformat() for h in hols[:6]],
            "versions": [{
                "id": v.id, "name": v.name, "valid_from": v.valid_from, "prices_include_vat": v.prices_include_vat,
                "valid_to": version_valid_to(sched, v), "status": version_status(sched, v, today),
                "holidays_as": v.holidays_as,
                "capacity_steps": [{"upper_kw": st.upper_kw, "monthly_nok": st.monthly_nok}
                                   for st in sorted(v.capacity_steps, key=lambda x: (x.upper_kw <= 0, x.upper_kw))],
                "default_price": v.default_price, "energy_fee": v.energy_fee,
                "periods": [{"id": p.id, "name": p.name, "price": p.price, "days": list(p.days),
                             "start_hour": int(p.start_hour), "end_hour": int(p.end_hour), "months": list(p.months),
                             "entity": self.own_entity_id("number", f"{self.hub_entry.entry_id}_grid_period_{p.id}")}
                            for p in v.periods],
            } for v in self.price_engine.grid_tariff.versions],
        }

    async def async_apply_grid_tariff(self, schedule: GridTariffSchedule) -> None:
        """Called by the options flow: store the edited tariff and reload the hub so that
        per-period price entities and capacity-step options are rebuilt."""
        schedule.sort()
        self.price_engine.grid_tariff = schedule
        steps = self.price_engine.capacity_uppers()
        if steps and self.price_engine.selected_tariff_kw not in steps:
            self.price_engine.set_selected_tariff_kw(min(steps, key=lambda u: abs(u - self.price_engine.selected_tariff_kw)))
        await self._async_persist_state()
        self.hass.async_create_task(self.hass.config_entries.async_reload(self.hub_entry.entry_id))

    def _restore_settings(self, settings: dict[str, Any]) -> None:
        # grid tariff first: the selected capacity step is validated against its steps
        self.price_engine.grid_tariff = GridTariffSchedule.from_list(settings.get("grid_tariff"))
        pe = self.price_engine
        lists_stored = bool(settings.get("price_lists") or settings.get("supplier_lists"))
        if settings.get("price_lists"):
            pe.price_lists = PriceListSchedule.from_list(settings["price_lists"])
        if settings.get("supplier_lists"):
            pe.supplier_lists = PriceListSchedule.from_list(settings["supplier_lists"])
        elif lists_stored:
            # 2.17.0/2.17.1 stores: the mark-up was a single setting – it becomes the first supplier list
            pe.supplier_lists = PriceListSchedule.from_list([{
                "id": "supplier", "name": "Supplier agreement", "valid_from": "2000-01-01",
                "supplier_markup_nok": settings.get("supplier_markup_nok", 0.0)}])
        for key in PRICE_SETTINGS:
            if key in PRICE_LIST_FIELDS and lists_stored:
                continue                 # 2.16.0: the price lists hold these (older stores: first list)
            if key in settings:
                setattr(self.price_engine, key, type(getattr(self.price_engine, key))(settings[key]))
        if "price_model" in settings:
            self.price_engine.price_model = PriceModel(settings["price_model"])
        if "selected_tariff_kw" in settings:
            self.price_engine.set_selected_tariff_kw(float(settings["selected_tariff_kw"]))
        if "internal_limit_a" in settings:
            self.limiters.internal_limit_a = float(settings["internal_limit_a"])
        if "priority_profile" in settings:
            self.priority_profile = PriorityProfile(settings["priority_profile"])
        self.occupancy = OccupancyProfile.from_dict(settings.get("occupancy"))
        if self.occupancy.ensure_house_week():          # 2.15.0: old clock times -> house schedule
            _LOGGER.info("Occupancy times converted into the house schedule")
        self.schedules = ScheduleStore.from_dict(settings.get("schedules"))
        self.notify_receivers = [{"service": str(r.get("service")), "errors_only": bool(r.get("errors_only"))}
                                 for r in settings.get("notify_receivers") or [] if isinstance(r, dict) and r.get("service")]
        self._notify_migrated = bool(settings.get("notify_migrated"))
        self.presence = PresenceSettings.from_dict(settings.get("presence"))
        self.control = ControlSettings.from_dict(settings.get("control"))
        self.price_engine.buffer_kwh = max(0.0, min(1.0, float(self.control.tariff_buffer_kwh)))
        self.decision_log.days = max(0, int(self.control.log_days))
        self.inner_doors = zone_doors.parse_doors(settings.get("inner_doors"))
        self.panel_ui = self._parse_panel_ui(settings.get("panel_ui"))
        self.priority_off = self._parse_priority_off(settings.get("priority_off"))
        self.eco_hold_off = {str(x) for x in (settings.get("eco_hold_off") or []) if x}

    def _restore_runtime(self, rt: dict[str, Any]) -> None:
        def _dt(val: str | None) -> datetime | None:
            return dt_util.parse_datetime(val) if val else None

        self.mode = GridMode(rt.get("mode", GridMode.HOME))
        self.arrival_time = _dt(rt.get("arrival_time"))
        self.departure_time = _dt(rt.get("departure_time"))
        self.away_since = _dt(rt.get("away_since"))
        self.arrived_at = _dt(rt.get("arrived_at"))
        self._mode_seen = self.mode
        self.auto_mode = dict(rt["auto_mode"]) if isinstance(rt.get("auto_mode"), dict) else None
        # not stored before 2.30.1: an old, false change to Arriving must be able to end
        self.arriving_auto = bool(rt.get("arriving_auto", self.mode == GridMode.ARRIVING))
        self._occ_sched_last = rt.get("occupancy_sched_last") or None
        sig = rt.get("booking_sig")
        self._booking_sig = tuple(sig) if isinstance(sig, list) else None
        self.booking_override = bool(rt.get("booking_override", False))
        if "pipe_limiter_switches" in rt:            # before 2.30.2 the count held the limiter's switchings too: start again
            for key, store in (("pipe_switches", self._pipe_switch_ts), ("pipe_limiter_switches", self._pipe_limiter_ts)):
                for k, v in (rt.get(key) or {}).items():
                    store[k] = [t for t in (_dt(x) for x in v or []) if t is not None]
        for k, v in (rt.get("pipe_cut") or {}).items():
            if (since := _dt(v[0])) is not None:
                self._pipe_cut[k] = (since, float(v[1]))
        self._pipe_owed.update({k: float(v) for k, v in (rt.get("pipe_owed") or {}).items()})
        self.committed.update({k: bool(v) for k, v in rt.get("committed", {}).items()})
        self.ev_manual_a.update({k: int(v) for k, v in (rt.get("ev_manual_a") or {}).items() if v})
        self.priority_now.update({k: bool(v) for k, v in rt.get("priority_now", {}).items()})
        self.target_soc.update({k: float(v) for k, v in rt.get("target_soc", {}).items()})
        self.finish_by.update({k: _dt(v) for k, v in rt.get("finish_by", {}).items()})
        self.runtime_hours.update({k: float(v) for k, v in rt.get("runtime_hours", {}).items()})
        self.ev_deadline_enabled.update({k: bool(v) for k, v in rt.get("ev_deadline_enabled", {}).items()})
        self.ev_min_soc_enabled.update({k: bool(v) for k, v in rt.get("ev_min_soc_enabled", {}).items()})
        self.ev_min_soc.update({k: float(v) for k, v in rt.get("ev_min_soc", {}).items()})
        self.ev_session_start.update({k: _dt(v) for k, v in rt.get("ev_session_start", {}).items()})
        self._ev_events.update({k: list(v)[-30:] for k, v in (rt.get("ev_events") or {}).items() if isinstance(v, list)})
        self.ev_min_since.update({k: _dt(v) for k, v in rt.get("ev_min_since", {}).items()})
        self._ev_was_connected.update({k: bool(v) for k, v in rt.get("ev_connected", {}).items()})
        sel = rt.get("occupancy_selected")
        sel = STATE_HOME if sel == "home_office" else sel          # 2.15.0: no live home-office state
        self.occupancy_selected = sel if sel in OCC_SELECT_OPTIONS else None
        self.ev_tx_cache.update({k: int(v) for k, v in rt.get("ev_tx_cache", {}).items() if str(v).isdigit() and int(v) > 0})
        adv = rt.get("step_advice")
        self.step_advice = dict(adv) if isinstance(adv, dict) else None
        self._step_advice_history = [float(x) for x in rt.get("step_advice_history", [])][-7:]
        self._step_advice_day = str((self.step_advice or {}).get("ts", ""))[:10]
        self.warmup_margin.update({k: int(v) for k, v in rt.get("warmup_margin", {}).items() if str(v).isdigit()})
        self.cop_tables.update({k: [[float(x) for x in p] for p in v] for k, v in rt.get("cop_tables", {}).items()})
        self.zone_sensors.update({k: [str(x) for x in v] for k, v in rt.get("zone_sensors", {}).items() if isinstance(v, list)})
        self.floor_models.update({k: FloorModel([float(x) for x in v]) for k, v in rt.get("floor_models", {}).items()
                                  if isinstance(v, (list, tuple)) and len(v) == 5})
        for k, v in rt.get("temp_offset", {}).items():
            try:
                self.temp_offset[k] = max(-TEMP_OFFSET_MAX, min(TEMP_OFFSET_MAX, float(v)))
            except (TypeError, ValueError):
                pass
        self.room_state.update({k: dict(v) for k, v in rt.get("room_state", {}).items()
                                if isinstance(v, dict) and v.get("state") in ROOM_STATES})

    def _collect_store_data(self) -> dict[str, Any]:
        now = dt_util.now()
        pe = self.price_engine
        d = self.store.data
        d["current_month"] = now.strftime("%Y-%m")
        d["monthly_energy_kwh"] = pe.monthly_energy_kwh
        d["monthly_cost_nok"] = pe.monthly_cost_nok
        d["daily_peaks"] = pe.daily_peaks
        d["measured_peaks"] = pe.measured_peaks
        d["peak_overrides"] = pe.peak_overrides
        d["active_tariff_kw"] = pe.active_tariff_kw
        d["approved_tariff_kw"] = pe.approved_tariff_kw
        d["spot_history"] = pe.spot_history
        d["spot_forecasts"] = pe.spot_forecasts
        d["forecast_errors"] = pe.forecast_errors
        d["outdoor_history"] = pe.outdoor_history
        d["thermal_zones"] = {zid: z.to_dict() for zid, z in self.zones.items()}
        d["hotwater_models"] = {tid: m.to_dict() for tid, m in self.tanks.items()}
        d["appliance_models"] = {aid: m.to_dict() for aid, m in self.appliances.items()}
        d["priorities_plan"] = dict(self.plan_priority)
        d["priorities_dist"] = dict(self.dist_priority)
        d["settings"] = {
            **{k: getattr(pe, k) for k in PRICE_SETTINGS},
            "price_model": pe.price_model.value,
            "selected_tariff_kw": pe.selected_tariff_kw,
            "internal_limit_a": self.limiters.internal_limit_a,
            "priority_profile": self.priority_profile.value,
            "grid_tariff": pe.grid_tariff.to_list(),
            "price_lists": pe.price_lists.to_list(),
            "supplier_lists": pe.supplier_lists.to_list(),
            "occupancy": self.occupancy.to_dict(),
            "control": self.control.to_dict(),
            "schedules": self.schedules.to_dict(),
            "notify_receivers": [dict(r) for r in self.notify_receivers],
            "notify_migrated": True,
            "presence": self.presence.to_dict(),
            "inner_doors": [dict(x) for x in self.inner_doors],
            "eco_hold_off": sorted(self.eco_hold_off),
            "panel_ui": dict(self.panel_ui),
            "priority_off": list(self.priority_off),
        }
        iso = lambda v: v.isoformat() if v else None  # noqa: E731
        d["runtime"] = {
            "mode": self.mode.value,
            "arrival_time": iso(self.arrival_time),
            "departure_time": iso(self.departure_time),
            "away_since": iso(self.away_since),
            "arrived_at": iso(self.arrived_at),
            "auto_mode": self.auto_mode,
            "arriving_auto": self.arriving_auto,
            "booking_sig": list(self._booking_sig) if self._booking_sig else None,
            "occupancy_sched_last": self._occ_sched_last,
            "booking_override": self.booking_override,
            "pipe_switches": {k: [t.isoformat() for t in v] for k, v in self._pipe_switch_ts.items() if v},
            "pipe_limiter_switches": {k: [t.isoformat() for t in v] for k, v in self._pipe_limiter_ts.items() if v},
            "pipe_cut": {k: [since.isoformat(), round(h, 3)] for k, (since, h) in self._pipe_cut.items()},
            "pipe_owed": {k: round(v, 3) for k, v in self._pipe_owed.items()},
            "committed": dict(self.committed),
            "ev_manual_a": dict(self.ev_manual_a),
            "priority_now": dict(self.priority_now),
            "target_soc": dict(self.target_soc),
            "finish_by": {k: iso(v) for k, v in self.finish_by.items()},
            "runtime_hours": dict(self.runtime_hours),
            "occupancy_selected": self.occupancy_selected,
            "room_state": dict(self.room_state),
            "ev_tx_cache": dict(self.ev_tx_cache),
            "step_advice": self.step_advice,
            "step_advice_history": list(self._step_advice_history),
            "warmup_margin": dict(self.warmup_margin),
            "zone_sensors": dict(self.zone_sensors),
            "cop_tables": dict(self.cop_tables),
            "temp_offset": dict(self.temp_offset),
            "floor_models": {k: [round(x, 4) for x in m.sums] for k, m in self.floor_models.items()},
            "ev_deadline_enabled": dict(self.ev_deadline_enabled),
            "ev_min_soc_enabled": dict(self.ev_min_soc_enabled),
            "ev_min_soc": dict(self.ev_min_soc),
            "ev_session_start": {k: iso(v) for k, v in self.ev_session_start.items()},
            "ev_events": {k: list(v)[-30:] for k, v in self._ev_events.items()},
            "ev_min_since": {k: iso(v) for k, v in self.ev_min_since.items()},
            "ev_connected": dict(self._ev_was_connected),
        }
        d["hour"] = {"key": self._hour_key, "device_kwh": dict(self._hour_dev_kwh),
                     "tracker": self.hour_meter.to_dict()}
        d["notifier"] = self.notifier.to_dict()
        d["own_hours"] = dict(self.own_hours)
        d["meter_watch"] = {k: w.to_dict() for k, w in self.meter_watch.items()}
        d["ev_preheat_learned"] = {k: [list(x) for x in v] for k, v in self.ev_preheat_learned.items()}
        d["own_uncertain"] = sorted(self.own_uncertain)
        d["hour_decisions"] = {k: dict(v) for k, v in self.hour_decisions.items()}
        d["hour_checks"] = [dict(x) for x in self.hour_checks]
        d["shadow"] = self.shadow.to_dict()
        d["reference"] = self.reference.to_dict()
        d["consumption"] = self.consumption.to_dict()
        d["consumption_backfill_days"] = self._consumption_backfill_days
        d["plan_history"] = self.plan_history[-168:]
        d["day_counters"] = {"day": self._day_key, "energy": self._day_energy_kwh, "runtime": self._day_runtime_h}
        return d

    @callback
    def schedule_save(self) -> None:
        self.store.schedule_save(self._collect_store_data)

    async def _async_persist_state(self) -> None:
        self._collect_store_data()
        await self.store.async_save()

    async def async_settings_changed(self, reprice: bool = True, replan: bool = True, immediate: bool = False) -> None:
        """Call from entities after any user change: persist + recompute.

        ``immediate`` (occupancy, bedroom state, mode): the household changed what it needs, so
        every device may get its new setpoint at once – command patience is skipped for the first
        command after the new plan (2.14.5). Set only after the replan, so the old plan's value
        cannot use up that exception."""
        self.schedule_save()
        if reprice:
            await self.async_run_price_update()
        if replan:
            await self.async_run_planner()
        if immediate:
            self._user_change_ts = dt_util.now()
        await self.async_request_refresh()

    def register_subentry(self, entry: ConfigEntry) -> None:
        data = {**entry.data, **entry.options}
        etype = data.get("entry_type")
        if etype == ENTRY_TYPE_ZONE:
            zid = data.get(CONF_ZONE_ID, entry.entry_id)
            self.zone_windows[zid] = window_list(data.get(CONF_WINDOW_SENSOR))
            self.zone_cfg[zid] = {"name": data.get(CONF_ZONE_NAME, entry.title), "area": data.get(CONF_ZONE_AREA_M2, 30.0),
                                  "insulation": data.get(CONF_INSULATION_CLASS, InsulationClass.STANDARD),
                                  "window": window_list(data.get(CONF_WINDOW_SENSOR)),
                                  "other_heat": data.get(CONF_OTHER_HEAT) or OTHER_HEAT_NONE}
            if zid not in self.zones:
                alpha, beta = seed_thermal_parameters(
                    data.get(CONF_ZONE_AREA_M2, 30.0), data.get(CONF_INSULATION_CLASS, InsulationClass.STANDARD)
                )
                self.zones[zid] = ThermalZoneModel(zone_id=zid, alpha=alpha, beta=beta)
        elif etype == ENTRY_TYPE_DEVICE:
            eid = entry.entry_id
            self.device_entries[eid] = entry
            n = len(self.device_entries)
            self.committed.setdefault(eid, False)
            self.priority_now.setdefault(eid, False)
            self.plan_priority.setdefault(eid, int(self.store.data.get("priorities_plan", {}).get(eid, n)))
            self.dist_priority.setdefault(eid, int(self.store.data.get("priorities_dist", {}).get(eid, n)))
            self.target_soc.setdefault(eid, 80.0)
            self.finish_by.setdefault(eid, None)
            self.runtime_hours.setdefault(eid, 2.0)
            self.ev_deadline_enabled.setdefault(eid, True)
            self.ev_min_soc_enabled.setdefault(eid, True)
            self.ev_min_soc.setdefault(eid, 30.0)
            # read only – never controlled. 2.31.0: except that the limiters may pause the program of a dishwasher, washer or
            # dryer (appliance_limiter.py), when that is turned on in its settings
            if data.get(CONF_DEVICE_TYPE) in READ_ONLY_TYPES:
                cfg = self.device_cfg(eid)
                self.committed[eid] = data.get(CONF_DEVICE_TYPE) == DeviceType.APPLIANCE and bool(
                    cfg.get(CONF_APPL_MAY_PAUSE) and cfg.get(CONF_APPLIANCE_DEVICE))
            if data.get(CONF_DEVICE_TYPE) == DeviceType.APPLIANCE:
                self._appl_roles.pop(eid, None)      # re-detect after a configuration change
                self._appl_controls.pop(eid, None)
                m = self.appliances.get(eid)
                if m is None:
                    m = self.appliances[eid] = ApplianceModel(device_id=eid)
                m.default_kwh = float(data.get(CONF_APPL_DEFAULT_KWH) or 1.0)
                m.default_duration_h = float(data.get(CONF_APPL_DEFAULT_H) or 2.0)

    def unregister_subentry(self, entry_id: str) -> None:
        for store in (self.device_entries, self.committed, self.priority_now, self.plan_priority,
                      self.dist_priority, self.plans_72h, self.allocations):
            store.pop(entry_id, None)

    async def async_shutdown(self) -> None:
        try:
            self.decision_log._flush_minute()
            lines = self.decision_log.take_lines()
            if lines:
                await self.hass.async_add_executor_job(self.decision_log.write, lines, dt_util.now().date())
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Decision log: final write failed", exc_info=True)
        for unsub in self._unsubs + self._grid_unsubs:
            unsub()
        self._unsubs.clear()
        self._grid_unsubs.clear()
        await self._async_persist_state()

    # ------------------------------------------------------------------
    # Sensor helpers
    # ------------------------------------------------------------------
    def _read_float(self, entity_id: str | None, max_age_s: int | None = None) -> float | None:
        """Numeric state normalised to kW / kWh / A / °C. Returns None if missing or stale."""
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable", "none", ""):
            return None
        if max_age_s is not None and (dt_util.utcnow() - self._last_seen(state)).total_seconds() > max_age_s:
            return None
        try:
            val = float(state.state)
        except (ValueError, TypeError):
            return None
        unit = str(state.attributes.get("unit_of_measurement", "")).strip()
        factor = {"W": 0.001, "MW": 1000.0, "Wh": 0.001, "MWh": 1000.0, "mA": 0.001}.get(unit, 1.0)
        return val * factor

    @staticmethod
    def _last_seen(state) -> datetime:
        """When the source last REPORTED a value. HA only moves ``last_updated`` when the value
        changes; ``last_reported`` (HA 2024.3+) also moves when the same value is reported again.
        Using last_updated made stable readings (e.g. an EV at a steady 1.73 kW) look stale."""
        return getattr(state, "last_reported", None) or state.last_updated

    def _state_on(self, entity_id: str | None) -> bool | None:
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None or st.state in ("unknown", "unavailable"):
            return None
        return st.state.lower() in EV_ACTIVE_STATES

    def _timeout(self) -> int:
        return int(self._hub_cfg().get(CONF_SENSOR_TIMEOUT_S, SENSOR_STALE_DEFAULT_S))

    def device_cfg(self, entry_id: str) -> dict[str, Any]:
        entry = self.device_entries[entry_id]
        return {**entry.data, **entry.options}

    def get_device_live_power_kw(self, entry_id: str) -> float:
        return self.device_power(entry_id)[0]

    def device_power(self, entry_id: str) -> tuple[float, str]:
        """(live kW, source). Sources: ``measured`` (power sensor), ``measured_current`` (EV current
        sensor × 230 V), ``offered_current`` (current offered to the EV × 230 V), ``commanded``
        (current Power Controller sent × 230 V), ``hvac_action`` (on/off climate without a power
        sensor: heating = nominal, idle/off = 0), ``assumed`` (nominal / granted), ``off``.

        Device power sensors have NO staleness gate: a value is valid until the sensor becomes
        unavailable (many integrations only report on change). Only the grid meter is gated."""
        d = self.device_cfg(entry_id)
        live = self._read_float(d.get(CONF_POWER_SENSOR))
        if live is not None:
            return max(0.0, live), "measured"
        if d.get(CONF_DEVICE_TYPE) == DeviceType.SIMPLE_APPLIANCE:
            return (float(d.get(CONF_NOMINAL_POWER_KW) or 0.0), "assumed") if self.simple_status(entry_id)["running"] \
                else (0.0, "off")
        if d.get(CONF_DEVICE_TYPE) == DeviceType.APPLIANCE:
            s_ = self.appliance_status(entry_id)
            if s_["state_class"] == "running" and s_["expected_duration_h"] and not s_.get("paused"):
                return round(float(s_["expected_kwh"] or 0) / float(s_["expected_duration_h"]), 3), "assumed"
            return 0.0, "off"
        if d.get(CONF_DEVICE_TYPE) == DeviceType.EV_CHARGER:
            charging = None
            raw, _ = self.ev_status(d)
            if raw is not None:
                info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower())
                charging = info[1] if info else None
            if charging is None:
                sw = self.hass.states.get(d.get(CONF_EV_CHARGE_SWITCH)) if d.get(CONF_EV_CHARGE_SWITCH) else None
                charging = bool(sw and sw.state == "on")
            if not charging:
                return 0.0, "off"
            for key, src in ((CONF_EV_CURRENT_SENSOR, "measured_current"), (CONF_EV_OFFERED_SENSOR, "offered_current")):
                a = self._read_float(d.get(key))
                if a is not None:
                    return round(max(0.0, a) * 230.0 / 1000.0, 3), src
            return round(float(self._last_ev_target_a.get(entry_id, 0)) * 230.0 / 1000.0, 3), "commanded"
        if d.get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING and d.get(CONF_HEATER_KIND, HEATER_ON_OFF) == HEATER_ON_OFF:
            kw = self._hvac_action_kw(d)
            if kw is not None:
                return kw, "hvac_action"
        if d.get(CONF_DEVICE_TYPE) == DeviceType.PIPE_HEATING:
            # 2.25.0: a cable without a power sensor uses its full power while its switch is on
            st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            return (float(d.get(CONF_NOMINAL_POWER_KW) or 0.0), "assumed") if st and st.state == "on" else (0.0, "off")
        alloc = self.allocations.get(entry_id)
        if alloc and alloc.allowed_kw > 0 and alloc.status != DistStatus.REDISTRIBUTING:
            if d.get(CONF_HEATER_KIND) == "stepless":
                return float(alloc.allowed_kw), "assumed"
            return float((d.get(CONF_NOMINAL_POWER_KW) or 0.0)), "assumed"
        return 0.0, "off"

    def _silent_s(self, entity_id: str | None, now: datetime, value_counts: bool = True) -> float:
        """Seconds an entity has been 'dead': unavailable/unknown/missing, or – when
        ``value_counts`` – not reporting a new value. 0 when it is fine (or not configured)."""
        if not entity_id:
            return 0.0
        st = self.hass.states.get(entity_id)
        if st is None:
            return max(0.0, (now - self._started_at).total_seconds())
        if st.state in ("unknown", "unavailable", "none", ""):
            return max(0.0, (now - st.last_updated).total_seconds())
        return max(0.0, (now - self._last_seen(st)).total_seconds()) if value_counts else 0.0

    def water_temp_c(self, d: dict[str, Any], max_age_s: float) -> float | None:
        """Tank temperature, or None when it has not been reported for ``max_age_s``."""
        ent = d.get(CONF_WATER_TEMP_SENSOR)
        if not ent or self._silent_s(ent, dt_util.now()) > max_age_s:
            return None
        return self._read_float(ent)

    def hotwater_health(self, eid: str, now: datetime | None = None) -> dict[str, Any]:
        """Sensor watch for a water heater: how long the switch / tank sensor has been dead and
        whether hot-water safe mode applies (temperature dead for 2 h -> heat regardless)."""
        now = now or dt_util.now()
        d = self.device_cfg(eid)
        if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HOTWATER:
            return {}
        temp_s = self._silent_s(d.get(CONF_WATER_TEMP_SENSOR), now)
        sw_s = self._silent_s(d.get(CONF_TARGET_ENTITY), now, value_counts=False)
        return {"temp_silent_s": round(temp_s), "switch_silent_s": round(sw_s),
                "temp_dead": temp_s > HOTWATER_SENSOR_WARN_S, "switch_dead": sw_s > HOTWATER_SENSOR_WARN_S,
                "safe_mode": bool(d.get(CONF_WATER_TEMP_SENSOR)) and temp_s > HOTWATER_SAFE_MODE_S}

    def hotwater_warnings(self, eid: str) -> list[str]:
        h = self.hotwater_health(eid)
        out = []
        if h.get("safe_mode"):
            out.append(f"Safe mode: no tank temperature for {h['temp_silent_s'] / 3600:.1f} h – heating to the nominal "
                       "temperature until a new reading arrives.")
        elif h.get("temp_dead"):
            out.append(f"Tank temperature not reported for {h['temp_silent_s'] / 60:.0f} min "
                       "(safe mode after 2 h).")
        if h.get("switch_dead"):
            out.append(f"Switch unavailable for {h['switch_silent_s'] / 60:.0f} min – cannot be controlled.")
        return out

    # what a device needs to work, per type: (config key, label, also stale when no new value)
    WATCHED_ENTITIES = {
        DeviceType.CLIMATE_HEATING: [(CONF_TARGET_ENTITY, "the heater", False), (CONF_POWER_SENSOR, "the power sensor", False),
                                     (CONF_ROOM_TEMP_SENSOR, "the room thermometer", True),
                                     (CONF_AIR_TEMP_SENSOR, "the air thermometer", True)],
        DeviceType.EV_CHARGER: [(CONF_TARGET_ENTITY, "Charge Control", False), (CONF_EV_STATUS_SENSOR, "the connector status", False),
                                (CONF_POWER_SENSOR, "the power sensor", False)],
        DeviceType.SWITCH: [(CONF_TARGET_ENTITY, "the switch", False), (CONF_POWER_SENSOR, "the power sensor", False)],
        DeviceType.PIPE_HEATING: [(CONF_TARGET_ENTITY, "the switch", False), (CONF_POWER_SENSOR, "the power sensor", False),
                                  (CONF_PIPE_TEMP_SENSOR, "the pipe thermometer", True)],
        # an appliance's own entities (e.g. Home Connect) are often unavailable while it is switched off
        DeviceType.APPLIANCE: [(CONF_POWER_SENSOR, "the power sensor", False)],
        DeviceType.SIMPLE_APPLIANCE: [(CONF_SA_STATE_ENTITY, "the state entity", False), (CONF_POWER_SENSOR, "the power sensor", False)],
    }

    def device_dead(self, eid: str, now: datetime | None = None) -> list[tuple[str, float, bool]]:
        """2.21.0: entities of a device that are dead – (label, seconds, unavailable?) each.

        Unavailable / unknown / missing for DEVICE_DEAD_S counts for every watched entity. A room
        thermometer also counts when it has not reported for ROOM_TEMP_SILENT_S (HA's last_reported
        moves on every report, also an unchanged value). Power and switch entities often report only
        on change, so silence alone is normal for them. Water heaters have their own watch."""
        now = now or dt_util.now()
        d = self.device_cfg(eid)
        try:
            dtype = DeviceType(d.get(CONF_DEVICE_TYPE))
        except ValueError:
            return []
        out = []
        seen: set[str] = set()
        for key, label, value_counts in self.WATCHED_ENTITIES.get(dtype, []):
            ent = d.get(key)
            if not ent or ent in seen:
                continue
            seen.add(ent)
            st = self.hass.states.get(ent)
            unavailable = st is None or st.state in ("unknown", "unavailable", "none", "")
            secs = self._silent_s(ent, now, value_counts=value_counts and not unavailable)
            if (unavailable and secs > DEVICE_DEAD_S) or (not unavailable and value_counts and secs > ROOM_TEMP_SILENT_S):
                out.append((label, secs, unavailable))
        return out

    @staticmethod
    def _dead_text(dead: list[tuple[str, float, bool]]) -> list[str]:
        def dur(s: float) -> str:
            return f"{s / 3600:.1f} h" if s >= 5400 else f"{s / 60:.0f} min"
        return [f"{label[0].upper()}{label[1:]} ({'unavailable' if unav else 'no new reading'}) for {dur(secs)}."
                for label, secs, unav in dead]

    def device_dead_warnings(self, eid: str) -> list[str]:
        return self._dead_text(self.device_dead(eid))

    def hotwater_safe_mode(self, eid: str, now: datetime | None = None) -> bool:
        return bool(self.hotwater_health(eid, now).get("safe_mode"))

    def open_windows(self, entities: list[str] | None) -> list[str]:
        """Names of the door/window sensors that are open now (2.14.0: several per zone)."""
        out = []
        for ent in entities or []:
            st = self.hass.states.get(ent)
            if st is not None and st.state == "on":
                out.append(str(st.attributes.get("friendly_name") or ent))
        return out

    def _hvac_action_kw(self, d: dict[str, Any]) -> float | None:
        """Live power of an on/off climate device from its ``hvac_action`` attribute: *heating* =
        nominal power, *idle* / *off* = 0. None when the attribute is missing or the entity has
        not reported anything for 5 minutes (then the old assumption is used)."""
        st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
        if st is None or st.state in ("unknown", "unavailable"):
            return None
        action = str(st.attributes.get("hvac_action") or "").lower()
        if not action:
            return None
        if (dt_util.utcnow() - self._last_seen(st)).total_seconds() > HVAC_ACTION_MAX_AGE_S:
            return None
        if action in ("heating", "preheating"):
            return float(d.get(CONF_NOMINAL_POWER_KW) or 0.0)
        return 0.0

    def _command_text(self, service: str, data: dict[str, Any]) -> str:
        """'set 21 °C – heating for the arrival' for the logbook (2.29.0)."""
        val = data.get("value")
        what = {"turn_on": "switched on", "turn_off": "switched off",
                "set_temperature": f"set {float(data.get('temperature') or 0):g} °C",
                "set_hvac_mode": f"set mode {data.get('hvac_mode')}", "set_fan_mode": f"set fan {data.get('fan_mode')}",
                "set_value": f"set {val:g}" if isinstance(val, (int, float)) else "set a value"}.get(service, service)
        ent = data.get("entity_id")
        eid = next((e for e in self.device_entries if ent and ent in (
            self.device_cfg(e).get(CONF_TARGET_ENTITY), self.device_cfg(e).get(CONF_EV_CHARGE_SWITCH))), None)
        if eid is None:
            return what
        alloc = self.allocations.get(eid)
        slots = self.plan_slots.legionella_slots.get(eid) if self.plan_slots else None
        if not self.committed.get(eid):
            why = "released from control"
        elif self.priority_now.get(eid):
            why = "Priority now"
        elif self.warning_active and alloc is not None and alloc.status == DistStatus.HOLD:
            why = "power is limited"
        elif slots and self.slot_idx() in slots:
            why = "legionella cycle"
        elif self.mode == GridMode.ARRIVING:
            why = "heating for the arrival" if service == "set_temperature" else "following the plan (Arriving)"
        elif self.mode == GridMode.AWAY:
            why = "following the plan (Away)"
        else:
            why = "following the plan"
        return f"{what} – {why}"

    def _sign_command(self, domain: str, service: str, data: dict[str, Any], text: str | None,
                      log_entity: str | None) -> Context | None:
        """2.29.0: the context of a command, so the logbook can say that Power Controller sent it, and a
        line of its own on the entity (devices that answer late lose the context)."""
        if domain in ("notify", "persistent_notification"):
            return None
        ctx = Context()
        try:
            entity = data.get("entity_id") or log_entity
            message = text or self._command_text(service, data)
            self.hass.bus.async_fire(EVENT_COMMAND, {"entity_id": entity, "service": f"{domain}.{service}",
                                                     "message": message}, context=ctx)
            if entity:
                self.hass.bus.async_fire("logbook_entry", {"name": "Power Controller", "message": message,
                                                           "domain": DOMAIN, "entity_id": entity},
                                         context=ctx)       # 2.30.0: or the line says "No cause was recorded"
        except Exception:  # noqa: BLE001 – the log must never stop a command
            _LOGGER.debug("Could not sign %s.%s", domain, service, exc_info=True)
        return ctx

    async def _safe_call(self, domain: str, service: str, data: dict[str, Any], blocking: bool = False,
                         text: str | None = None, log_entity: str | None = None) -> bool:
        """Service call that never takes the control loop down. ``blocking`` waits for the
        result so a rejected command (e.g. OCPP) is detected."""
        if not self.hass.services.has_service(domain, service):
            _LOGGER.warning("Service %s.%s not available (integration not loaded?)", domain, service)
            return False
        self.last_call_error = None
        try:
            await self.hass.services.async_call(domain, service, data, blocking=blocking,
                                                context=self._sign_command(domain, service, data, text, log_entity))
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Service %s.%s failed: %s", domain, service, err)
            self.last_call_error = str(err)
            return False

    async def _call_with_response(self, domain: str, service: str, data: dict[str, Any]) -> dict | None:
        if not self.hass.services.has_service(domain, service):
            return None
        try:
            return await self.hass.services.async_call(domain, service, data, blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("%s.%s with response failed: %s", domain, service, err)
            return None

    # ------------------------------------------------------------------
    # Schedules & weather (per hour, not "current state copied 72 times")
    # ------------------------------------------------------------------
    async def _async_schedule_masks(self, entity_ids: set[str], start: datetime) -> dict[str, list[bool]]:
        masks: dict[str, list[bool]] = {}
        schedule_ids = sorted(e for e in entity_ids if e.startswith("schedule."))
        weekly: dict[str, Any] = {}
        if schedule_ids:
            resp = await self._call_with_response("schedule", "get_schedule", {"entity_id": schedule_ids})
            weekly = resp or {}
        for ent in entity_ids:
            if ent in weekly and isinstance(weekly[ent], dict):
                masks[ent] = self._mask_from_weekly(weekly[ent], start)
            else:
                masks[ent] = self._mask_from_state(ent, start)
        return masks

    @staticmethod
    def _mask_from_weekly(week: dict[str, list[dict]], start: datetime) -> list[bool]:
        def _mins(s: str) -> int:
            parts = [int(p) for p in str(s).split(":")[:2]]
            return parts[0] * 60 + parts[1]

        mask = []
        for t in range(PLANNING_HORIZON_HOURS):
            ts = start + timedelta(hours=t)
            mid = ts.hour * 60 + 30
            blocks = week.get(WEEKDAYS[ts.weekday()], []) or []
            on = False
            for blk in blocks:
                frm, to = _mins(blk.get("from", "0:0")), _mins(blk.get("to", "0:0"))
                to = 24 * 60 if to == 0 else to
                if frm <= mid < to:
                    on = True
                    break
            mask.append(on)
        return mask

    def _mask_from_state(self, entity_id: str, start: datetime) -> list[bool]:
        """Fallback: current state until ``next_event``, opposite state after it."""
        st = self.hass.states.get(entity_id)
        if st is None:
            return [True] * PLANNING_HORIZON_HOURS
        cur = st.state == "on"
        nxt = st.attributes.get("next_event")
        nxt_dt = dt_util.parse_datetime(nxt) if isinstance(nxt, str) else nxt
        mask = []
        for t in range(PLANNING_HORIZON_HOURS):
            ts = start + timedelta(hours=t, minutes=30)
            mask.append(cur if (nxt_dt is None or ts < nxt_dt) else (not cur))
        return mask

    def weather_temp_now(self) -> float | None:
        """2.29.3: the current temperature of the hub's weather entity."""
        st = self.hass.states.get(self._hub_cfg().get(CONF_WEATHER_ENTITY) or "")
        if st is None or st.state in ("unknown", "unavailable"):
            return None
        try:
            return float(st.attributes.get("temperature"))
        except (TypeError, ValueError):
            return None

    def outdoor_now(self) -> float:
        """2.30.0: the outdoor sensor, else the weather entity, else the last known temperature."""
        for t in (self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR)), self.weather_temp_now(),
                  self._outdoor_last):
            if t is not None:
                return float(t)
        return 5.0

    # ------------------------------------------------------------------ COP of heat pumps (2.30.0)
    def cop_now(self, eid: str) -> float | None:
        curve = CopCurve.from_config(self.device_cfg(eid))
        return round(curve.at(self.outdoor_now()), 2) if curve else None

    def heat_per_kw_now(self, eid: str) -> float:
        d = self.device_cfg(eid)
        return heat_per_kw(float(d.get(CONF_HEATING_COEFFICIENT, 1.0)), CopCurve.from_config(d), self.outdoor_now())

    def sync_cop_tables(self) -> None:
        """A COP table was entered, changed or removed: convert what the room has learned, so the first plan
        does not count the heat pump's gain twice (it is part of the learned values until then)."""
        t_out = self.outdoor_now()
        old = dict(self.cop_tables)
        changed: set[str] = set()
        heaters = [e for e in self.device_entries
                   if self.device_cfg(e).get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING]
        for eid in heaters:
            curve = CopCurve.from_config(self.device_cfg(eid))
            pts = [list(p) for p in curve.points] if curve else []
            if eid in old and old[eid] != pts:
                changed.add(self.device_cfg(eid).get(CONF_ZONE_ID) or "default_zone")
            self.cop_tables[eid] = pts
        for zid in changed:
            zone = self.zones.get(zid)
            before = after = 0.0
            for e in heaters:
                d = self.device_cfg(e)
                if (d.get(CONF_ZONE_ID) or "default_zone") != zid:
                    continue
                pts = old.get(e, self.cop_tables[e])
                was = CopCurve(tuple((float(a), float(b)) for a, b in pts)) if pts else None
                kw = max(0.05, float(d.get(CONF_NOMINAL_POWER_KW) or 1.0))
                before += kw * heat_per_kw(float(d.get(CONF_HEATING_COEFFICIENT, 1.0)), was, t_out)
                after += kw * self.heat_per_kw_now(e)
            if zone is None or before <= 0 or after <= 0:
                continue
            zone.rescale_heat(after / before)
            self._zone_power_acc.pop(zid, None)
            self._last_zone_sample.pop(zid, None)
            self.external_heat.pop(zid, None)
            _LOGGER.info("Zone %s: COP table changed – the learned heat response is converted (÷ %.2f)", zid, after / before)
            self.schedule_save()

    def _replan_when_outdoor_is_back(self) -> None:
        """2.29.3: after a restart the first plan is often made before the temperature sensor and the
        weather entity are ready. Plan again when they are, not at the end of the hour."""
        if not self._outdoor_missing or self._planner_running:
            return
        seen = {"sensor": self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR)),
                "weather": self.weather_temp_now()}
        back = {k for k in self._outdoor_missing if seen[k] is not None}
        if back:
            self._outdoor_missing -= back
            _LOGGER.info("Outdoor temperature available again (%s): new plan", ", ".join(sorted(back)))
            self.hass.async_create_task(self.async_run_planner())

    async def _async_outdoor_forecast(self, start: datetime) -> list[float]:
        cfg = self._hub_cfg()
        sensor_t, weather_t = self._read_float(cfg.get(CONF_OUTDOOR_TEMP_SENSOR)), self.weather_temp_now()
        now_t = sensor_t if sensor_t is not None else weather_t
        self._outdoor_missing = {k for k, v in (("sensor", sensor_t), ("weather", weather_t)) if v is None}
        self._outdoor_last = now_t if now_t is not None else self._outdoor_last
        self._forecast_ok = False
        guess = self._outdoor_last if self._outdoor_last is not None else 5.0
        series = [now_t if now_t is not None else guess] * PLANNING_HORIZON_HOURS
        weather = cfg.get(CONF_WEATHER_ENTITY)
        if not weather:
            return series
        resp = await self._call_with_response("weather", "get_forecasts", {"entity_id": weather, "type": "hourly"})
        fc = ((resp or {}).get(weather) or {}).get("forecast") or []
        points: dict[int, float] = {}
        winds: dict[int, float] = {}
        w_st = self.hass.states.get(weather)
        to_ms = self._wind_to_ms(w_st.attributes.get("wind_speed_unit") if w_st else None)
        for item in fc:
            ts = dt_util.parse_datetime(str(item.get("datetime", "")))
            if ts is None:
                continue
            idx = int(round((dt_util.as_local(ts) - start).total_seconds() / 3600.0))
            if not 0 <= idx < PLANNING_HORIZON_HOURS:
                continue
            if item.get("temperature") is not None:
                points[idx] = float(item["temperature"])
            if item.get("wind_speed") is not None:
                try:
                    winds[idx] = float(item["wind_speed"]) * to_ms
                except (TypeError, ValueError):
                    pass
        self._forecast_ok = bool(points)
        if not points:
            _LOGGER.debug("%s gave no hourly temperature forecast", weather)
        # no reading now: the first forecast hour, not a guess (many forecasts start with the next hour)
        last = points[min(points)] if points and now_t is None else series[0]
        for t in range(PLANNING_HORIZON_HOURS):
            if t in points:
                last = points[t]
            series[t] = last if t > 0 or now_t is None else now_t
        # 2.25.0: wind per hour (m/s) for pipe heating cables
        try:
            w_now = float(w_st.attributes.get("wind_speed")) * to_ms if w_st and w_st.attributes.get("wind_speed") is not None else None
        except (TypeError, ValueError):
            w_now = None
        last_w = w_now if w_now is not None else (winds[min(winds)] if winds else 0.0)
        wind = []
        for t in range(PLANNING_HORIZON_HOURS):
            if t in winds:
                last_w = winds[t]
            wind.append(round(last_w, 2))
        self.wind_72h = wind
        return series

    @staticmethod
    def _wind_to_ms(unit: str | None) -> float:
        return {"km/h": 1 / 3.6, "mph": 0.44704, "kn": 0.514444, "ft/s": 0.3048}.get(str(unit or "m/s"), 1.0)

    def is_workday(self, day) -> bool:
        """Norwegian calendar, with the workday sensor overriding *today*."""
        if day == dt_util.now().date():
            st = self.hass.states.get(self._hub_cfg().get(CONF_WORKDAY_SENSOR) or "binary_sensor.workday_sensor")
            if st and st.state in ("on", "off"):
                return st.state == "on"
        return is_norwegian_workday(day)

    def _update_occupancy(self, start: datetime) -> None:
        self.occupancy.prune(start.date())
        if self.occupancy_selected is None:   # first start: begin in the schedule's state
            self.occupancy_selected = self.occupancy.state_at(dt_util.now(), self.is_workday)
        states = self.occupancy.hour_states(start, self.is_workday, PLANNING_HORIZON_HOURS)
        # Mode Away (out of town) ignores the selector; otherwise it decides the current hour(s)
        if self.mode != GridMode.AWAY:
            states = apply_selector(states, self.occupancy_selected)
        if self.booking_active():
            # 2.25.0: a short gap between two stays is kept at eco (nobody there), not Away
            for t in range(len(states)):
                if booking.in_eco_gap(self.booking_blocks or [], start + timedelta(hours=t, minutes=30)):
                    states[t] = {STATE_AWAY_WORK}
        self.occ_hour_states = states
        self.occ_start = start

    def occupancy_scheduled_now(self) -> str:
        return self.occupancy.state_at(dt_util.now(), self.is_workday)

    def occupancy_state_now(self) -> str:
        """Effective occupancy now: selector combined with the schedule (see occupancy.effective_state)."""
        if self.mode == GridMode.AWAY:
            return "out_of_town"
        if self.booking_active() and booking.in_eco_gap(self.booking_blocks or [], dt_util.now()):
            return STATE_AWAY_WORK
        return effective_state(self.occupancy_selected, self.occupancy_scheduled_now())

    def _follow_schedule(self) -> bool:
        """2.25.0, presence source *schedule*: at every scheduled change the Occupancy select takes
        the schedule's state. A change by hand lasts until the next scheduled change. True if set."""
        if self.presence.source != SOURCE_SCHEDULE:
            return False
        sched = schedule_select_state(self.occupancy_scheduled_now())
        if sched == self._occ_sched_last:
            return False
        self._occ_sched_last = sched
        self.schedule_save()
        if sched == self.occupancy_selected or sched not in OCC_SELECT_OPTIONS:
            return False
        _LOGGER.info("Occupancy follows the schedule: %s", sched)
        self.occupancy_selected = sched
        return True

    # ------------------------------------------------------------------ booking calendar (2.25.0)
    def booking_entity(self) -> str | None:
        return self._hub_cfg().get(CONF_BOOKING_CALENDAR) or None

    def booking_active(self) -> bool:
        """A booking calendar is configured, has been read, and Mode is not overridden by hand."""
        return bool(self.booking_entity()) and self.booking_blocks is not None and not self.booking_override

    @property
    def residence_type(self) -> str:
        """2.26.0: primary residence or cabin / part-time house (hub setting)."""
        return residence_type(self._hub_cfg())

    def ev_leaves_at(self) -> datetime | None:
        """2.26.0: at a cabin / part-time house the car leaves at the departure: the plan finishes the
        charge by then when the EV has no *Ready by* time. A primary residence: None (as before)."""
        if self.residence_type != RESIDENCE_PART_TIME:
            return None
        now = dt_util.now()
        stays = self.plan_stays()
        if stays is not None:
            return next((b for a, b in stays if a <= now < b), None)
        dep = self.departure_time
        return dep if self.mode == GridMode.HOME and dep is not None and dep > now else None

    def plan_stays(self) -> list[tuple[datetime, datetime]] | None:
        """Stays for the planner's Away mask; None = Mode / Arrival / Departure as before."""
        return booking.stay_intervals(self.booking_blocks or []) if self.booking_active() else None

    def booking_manual_change(self) -> None:
        """Mode, Arrival or Departure changed by hand (or by the presence input): it applies until
        the next booking boundary (an arrival or departure, or a changed stay)."""
        if self.booking_entity():
            self.booking_override = True

    async def _async_update_booking(self, now: datetime) -> None:
        cal = self.booking_entity()
        if not cal:
            return
        cfg = self._hub_cfg()
        resp = await self._call_with_response("calendar", "get_events", {
            "entity_id": cal,
            "start_date_time": (now - timedelta(days=booking.FETCH_BACK_DAYS)).isoformat(),
            "end_date_time": (now + timedelta(days=booking.FETCH_AHEAD_DAYS)).isoformat()})
        if resp is None:
            self.booking_error = f"{cal} could not be read"
            return
        events = (resp.get(cal) or {}).get("events") or []
        stays = booking.parse_events(events, dt_util.parse_datetime, lambda x: dt_util.as_local(dt_util.as_utc(x)),
                                     cfg.get(CONF_BOOKING_ALLDAY_ARRIVAL), cfg.get(CONF_BOOKING_ALLDAY_DEPARTURE))
        try:
            gap_h = float(cfg.get(CONF_BOOKING_ECO_GAP_H) if cfg.get(CONF_BOOKING_ECO_GAP_H) is not None
                          else booking.DEFAULT_ECO_GAP_H)
        except (TypeError, ValueError):
            gap_h = booking.DEFAULT_ECO_GAP_H
        blocks = booking.merge_stays(stays, gap_h)
        old = [b.to_dict() for b in self.booking_blocks] if self.booking_blocks is not None else None
        self.booking_blocks = blocks
        self.booking_error = None
        changed = old != [b.to_dict() for b in blocks]
        if self._apply_booking(dt_util.now()) or changed:
            await self._async_reprice_and_replan()

    def _apply_booking(self, now: datetime) -> bool:
        """Mode / Arrival / Departure from the booking calendar – only when the booking situation
        changes (a stay starts or ends, the current or next stay changed), so a manual change
        lasts until then. True if something was set."""
        if not self.booking_entity() or self.booking_blocks is None:
            return False
        sig = booking.signature(self.booking_blocks, now)
        if sig == self._booking_sig:
            return False
        self._booking_sig = sig
        self.booking_override = False
        cur, nxt = booking.state_at(self.booking_blocks, now)
        if cur is not None:
            if self.mode != GridMode.HOME:
                self.arrived_at = now
                self._auto_mode_change(GridMode.HOME, "a stay in the booking calendar has started")
            self.arrival_time = None
            self.departure_time = cur.end
        else:
            if self.mode == GridMode.HOME:
                self._auto_mode_change(GridMode.AWAY, "the stay in the booking calendar is over"
                                       + (f"; next arrival {nxt.start:%a %d %b %H:%M}" if nxt else ""))
            self.arrival_time = nxt.start if nxt else None
            # 2.25.7: the next stay's departure too (Away ignores it; at the arrival Mode turns Home and
            # the departure is already right)
            self.departure_time = nxt.end if nxt else None
        _LOGGER.info("Booking calendar: mode %s, arrival %s, departure %s", self.mode.value,
                     self.arrival_time, self.departure_time)
        self.schedule_save()
        return True

    def booking_payload(self) -> dict[str, Any] | None:
        cal = self.booking_entity()
        if not cal:
            return None
        now = dt_util.now()
        cur, nxt = booking.state_at(self.booking_blocks or [], now)
        return {"entity": cal, "read": self.booking_blocks is not None, "error": self.booking_error,
                "override": self.booking_override,
                "now": "gap" if cur is not None and cur.in_gap(now) else ("stay" if cur is not None else "empty"),
                "current": cur.to_dict() if cur else None, "next": nxt.to_dict() if nxt else None,
                "blocks": [b.to_dict() for b in (self.booking_blocks or []) if b.end > now][:20]}

    # ------------------------------------------------------------------ pipe heating (2.25.0)
    def pipe_cfg(self, d: dict) -> dict[str, Any]:
        def num(key, default, typ=float):
            try:
                v = d.get(key)
                return default if v is None or v == "" else typ(v)
            except (TypeError, ValueError):
                return default
        return {"on_c": num(CONF_PIPE_ON_C, pipe_heating.DEFAULT_ON_C),
                "off_c": num(CONF_PIPE_OFF_C, pipe_heating.DEFAULT_OFF_C),
                "critical_c": num(CONF_PIPE_CRITICAL_C, pipe_heating.DEFAULT_CRITICAL_C),
                "table": pipe_heating.parse_table(d.get(CONF_PIPE_HOURS_TABLE) or pipe_heating.DEFAULT_TABLE),
                "wind_factor": num(CONF_PIPE_WIND_FACTOR, pipe_heating.DEFAULT_WIND_FACTOR),
                "max_hour": num(CONF_PIPE_MAX_SWITCH_HOUR, pipe_heating.DEFAULT_MAX_SWITCH_HOUR, int),
                "max_day": num(CONF_PIPE_MAX_SWITCH_DAY, pipe_heating.DEFAULT_MAX_SWITCH_DAY, int)}

    def pipe_temp(self, d: dict) -> float | None:
        """The pipe's temperature, None without a sensor or when it has not reported for 3 h."""
        return self._read_float(d.get(CONF_PIPE_TEMP_SENSOR), max_age_s=ROOM_TEMP_SILENT_S) if d.get(CONF_PIPE_TEMP_SENSOR) else None

    def pipe_mode(self, d: dict) -> str:
        return pipe_heating.MODE_THERMOSTAT if self.pipe_temp(d) is not None else pipe_heating.MODE_HOURS

    def pipe_outdoor_now(self, d: dict) -> tuple[float | None, str | None]:
        """(outdoor temperature at the cable now, where it comes from: own / weather / sensor). 2.29.3: without
        an own sensor the colder of the weather entity and the hub's outdoor sensor – a sensor in the sun, by a
        wall or stuck on an old value must not switch the frost protection off."""
        own = self._read_float(d.get(CONF_PIPE_OUTDOOR_SENSOR)) if d.get(CONF_PIPE_OUTDOOR_SENSOR) else None
        if own is not None:
            return own, "own"
        found = [(t, src) for t, src in ((self.weather_temp_now(), "weather"),
                                         (self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR)), "sensor"))
                 if t is not None]
        return min(found, key=lambda x: x[0]) if found else (None, None)

    def pipe_outdoor_72h(self, d: dict) -> list[float]:
        """Outdoor temperature per hour for a cable: now (see above), then the weather forecast, moved by
        the difference to the cable's own outdoor sensor when it has one."""
        base = [float(t) for t in (self._plan_outdoor or self.price_engine.outdoor_forecast_72h or [])]
        now_c, src = self.pipe_outdoor_now(d)
        if now_c is None:
            if base and (self._forecast_ok or self._outdoor_last is not None):
                return base
            return [pipe_heating.UNKNOWN_OUTDOOR_C] * PLANNING_HORIZON_HOURS       # better too warm than frozen
        if not base or not self._forecast_ok:         # nothing known about the coming hours: as now
            return [now_c] * (len(base) or PLANNING_HORIZON_HOURS)
        if src == "own":
            ref = self.weather_temp_now()
            if ref is None:
                ref = base[0]
            off = max(-15.0, min(15.0, now_c - ref))
            base = [t + off for t in base]
        return [now_c] + base[1:]

    def pipe_fractions(self, d: dict) -> tuple[list[float], list[float]]:
        """(share of time on per hour, effective temperature per hour)."""
        pc = self.pipe_cfg(d)
        temps = self.pipe_outdoor_72h(d)
        wind = self.wind_72h or [0.0]
        t_eff = [pipe_heating.effective_temp(t, wind[min(i, len(wind) - 1)], pc["wind_factor"]) for i, t in enumerate(temps)]
        return [pipe_heating.hours_per_day(t, pc["table"]) / 24.0 for t in t_eff], t_eff

    def pipe_planned_on(self, eid: str, d: dict, now: datetime) -> bool:
        """Is this quarter one of the plan's heating blocks? 2.30.1: a plan made at xx:59 starts a minute later;
        that minute belongs to its first quarter (it was taken for "no plan", and the cable got a pulse every
        hour that used up the switching limit). Without a plan the heat account decides alone."""
        q = self.pipe_quarters.get(eid)
        if not q or self.plan_start is None:
            return False
        i = max(0, int((now - self.plan_start).total_seconds() // 900))
        return i < len(q) and bool(q[i])

    def _pipe_block_h(self, eid: str, is_on: bool, now: datetime) -> float | None:
        """Hours the running heating block has heated; None = no block. A cut by the limiter does not end it."""
        if is_on:
            return (now - self._pipe_on_since.get(eid, now)).total_seconds() / 3600.0
        cut = self._pipe_cut.get(eid)
        return cut[1] if cut else None

    def pipe_wants_on(self, eid: str, d: dict, now: datetime) -> bool:
        """What the plan / the thermostat wants – 2.30.2: whatever the limiter does meanwhile."""
        pipe_c, pc = self.pipe_temp(d), self.pipe_cfg(d)
        st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
        on_h = self._pipe_block_h(eid, bool(st and st.state == "on"), now)
        if pipe_c is not None:
            return pipe_heating.thermostat(pipe_c, on_h is not None, pc["on_c"], pc["off_c"])
        # 2.30.1: the plan says when, the account of heat owed says how long
        f = self.pipe_fractions(d)[0][0]
        owed = self._pipe_owed.get(eid, 0.0)
        want = pipe_heating.wants_heat(f, owed, self.pipe_planned_on(eid, d, now),
                                       pipe_heating.block_hours(f, pc["max_hour"], pc["max_day"]), on_h)
        if on_h is not None and not want and f > 0 and owed > -pipe_heating.PREPAID_MAX_H:
            return not pipe_heating.may_pause(self._pipe_switch_ts.get(eid, []), now, -owed / f, pc["max_hour"], pc["max_day"])
        return want

    def _pipe_account(self, eid: str, d: dict, now: datetime) -> None:
        """2.30.1: heat owed to a cable without a pipe thermometer, and how long it has been far behind."""
        st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
        is_on = bool(st and st.state == "on")
        last, self._pipe_tick[eid] = self._pipe_tick.get(eid), now
        if not is_on:
            self._pipe_on_since.pop(eid, None)
        elif eid not in self._pipe_on_since:
            cut = self._pipe_cut.pop(eid, None)
            if cut:                                  # 2.30.2: on again after the limiter: the block goes on
                self._pipe_on_since[eid] = now - timedelta(hours=cut[1])
            else:                                    # after a restart: when Power Controller switched it on
                times = self._pipe_switch_ts.get(eid) or [now]
                self._pipe_on_since[eid] = times[-1] if last is None else now
        if self.pipe_temp(d) is not None or not self.committed.get(eid):
            self._pipe_owed.pop(eid, None)
            self._pipe_behind_since.pop(eid, None)
            return
        f, pc = self.pipe_fractions(d)[0][0], self.pipe_cfg(d)
        if last is not None:
            hours = min(300.0, max(0.0, (now - last).total_seconds())) / 3600.0
            self._pipe_owed[eid] = pipe_heating.owed_after(self._pipe_owed.get(eid, 0.0), f, is_on, hours)
        late = pipe_heating.overdue_h(f, pipe_heating.block_hours(f, pc["max_hour"], pc["max_day"])) + pipe_heating.OWED_WARN_H
        if not is_on and f > 0 and self._pipe_owed.get(eid, 0.0) >= late:
            self._pipe_behind_since.setdefault(eid, now)
        else:
            self._pipe_behind_since.pop(eid, None)

    def pipe_critical(self, d: dict) -> bool:
        pipe_c = self.pipe_temp(d)
        return pipe_c is not None and pipe_c < self.pipe_cfg(d)["critical_c"]

    def _update_pipes(self, now: datetime) -> None:
        """Each cycle: what each cable wants, and how long a critical pipe has had its cable off."""
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.PIPE_HEATING:
                continue
            for store in (self._pipe_switch_ts, self._pipe_limiter_ts):
                store[eid] = pipe_heating.prune(store.get(eid, []), now)
            self._pipe_account(eid, d, now)
            self._pipe_want[eid] = self.pipe_wants_on(eid, d, now)
            if not self.committed.get(eid) or not (self._pipe_want[eid] or self.priority_now.get(eid)):
                self._pipe_cut.pop(eid, None)             # the block is over: the next start is a planned one
            st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            if self.pipe_critical(d) and not (st and st.state == "on"):
                self._pipe_crit_since.setdefault(eid, now)
            else:
                self._pipe_crit_since.pop(eid, None)

    async def _actuate_pipe(self, now: datetime, eid: str, d: dict, entity: str, allowed: bool, blocked: bool = False) -> None:
        """``blocked``: the cable should heat, but the limiter has no room for it. 2.30.2: switching it off for that,
        and on again afterwards, does not count against the switching limits and is not refused by them. Such a cut
        lasts PIPE_LIMITER_PAUSE_S or more, so a load right at the limit does not make the relay chatter."""
        st = self.hass.states.get(entity)
        if st is None or st.state in ("unknown", "unavailable"):
            return
        self.relay_foreign_change(eid, st, now)
        is_on = st.state == "on"
        if allowed == is_on:
            self._pipe_held.pop(eid, None)
            return
        pc = self.pipe_cfg(d)
        crit = self.pipe_critical(d)
        overload = self.warning_active and not allowed
        cut = self._pipe_cut.get(eid)
        limiter = cut is not None if allowed else blocked
        if not overload and not (allowed and crit):
            if self.relay_backed_off(eid, now):
                return
            if not self._can_switch(eid, now, PIPE_MIN_SWITCH_S):
                return
            if limiter:
                self._pipe_held.pop(eid, None)
                if allowed and now < self._pipe_back_at(eid):
                    return
            elif not pipe_heating.may_switch(self._pipe_switch_ts.get(eid, []), now, pc["max_hour"], pc["max_day"], on=allowed):
                self._pipe_held[eid] = "on" if is_on else "off"     # the switching limit is used up
                return
        domain = entity.split(".", 1)[0]
        text = None if not limiter else "switched on – there is room again" if allowed else "switched off – power is limited"
        if await self._safe_call(domain, "turn_on" if allowed else "turn_off", {"entity_id": entity}, text=text):
            self._last_switch_ts[eid] = now
            self._relay_cmd[eid] = ("on" if allowed else "off", now)
            (self._pipe_limiter_ts if limiter else self._pipe_switch_ts).setdefault(eid, []).append(now)
            if limiter and not allowed:
                self._pipe_cut[eid] = (now, self._pipe_block_h(eid, True, now) or 0.0)
            self._pipe_held.pop(eid, None)
            self.schedule_save()              # the count must survive a power cut

    def _pipe_back_at(self, eid: str) -> datetime | None:
        """2.30.2: a cable the limiter has cut: the earliest time it comes on again."""
        cut = self._pipe_cut.get(eid)
        return cut[0] + timedelta(seconds=PIPE_LIMITER_PAUSE_S) if cut else None

    def pipe_attributes(self, eid: str, d: dict, now: datetime) -> dict[str, Any]:
        """Card / panel: how the cable is run and why."""
        pc = self.pipe_cfg(d)
        frac, t_eff = self.pipe_fractions(d)
        times = self._pipe_switch_ts.get(eid, [])
        q = self.pipe_quarters.get(eid) or []
        i0 = max(0, int((now - self.plan_start).total_seconds() // 900)) if self.plan_start else 0
        nxt, f, owed = None, frac[0] if frac else 0.0, self._pipe_owed.get(eid, 0.0)
        block = pipe_heating.block_hours(f, pc["max_hour"], pc["max_day"])
        since, back = self._pipe_on_since.get(eid), self._pipe_back_at(eid)
        st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
        steady = bool(self._pipe_want.get(eid)) == (since is not None)      # else: held, changes as soon as it may
        if steady and since is not None and f < 0.999:            # on: until the block is done and nothing is owed
            left = block - (now - since).total_seconds() / 3600.0
            nxt = (now + timedelta(hours=max(0.0, left, owed / (1.0 - f)))).isoformat()
        elif steady and since is None and self.plan_start is not None:       # off: the next planned block
            nxt = next(((self.plan_start + timedelta(minutes=15 * i)).isoformat()
                        for i in range(i0 + 1, len(q)) if q[i]), None)
        return {"pipe_mode": self.pipe_mode(d),
                "pipe_temp": self.pipe_temp(d),
                "pipe_on_c": pc["on_c"], "pipe_off_c": pc["off_c"], "pipe_critical_c": pc["critical_c"],
                "pipe_critical": self.pipe_critical(d),
                "pipe_want_on": bool(self._pipe_want.get(eid)),
                "pipe_held": self._pipe_held.get(eid),
                "pipe_owed_h": round(owed, 2), "pipe_block_min": round(block * 60.0),
                "pipe_t_eff": round(t_eff[0], 1) if t_eff else None,
                "pipe_out_c": self.pipe_outdoor_now(d)[0], "pipe_out_source": self.pipe_outdoor_now(d)[1],
                "pipe_wind_ms": (self.wind_72h or [None])[0],
                "pipe_hours_per_day": round(frac[0] * 24.0, 2) if frac else 0.0,
                "pipe_hours_table": pipe_heating.table_text(pc["table"]),
                "pipe_quarters_24h": [bool(x) for x in q[i0:i0 + 96]],
                "pipe_next_change": nxt,
                "pipe_switches_hour": pipe_heating.switches_within(times, now, 3600),
                "pipe_switches_day": pipe_heating.switches_within(times, now, 86400),
                "pipe_max_switch_hour": pc["max_hour"], "pipe_max_switch_day": pc["max_day"],
                "pipe_limiter_day": pipe_heating.switches_within(self._pipe_limiter_ts.get(eid, []), now, 86400),
                "pipe_back_at": back.isoformat() if back and not (st and st.state == "on") else None,
                "runtime_today_h": round(self._day_runtime_h.get(eid, 0.0), 2)}

    def room_type(self, eid: str) -> str:
        return self.device_cfg(eid).get(CONF_ROOM_TYPE) or ROOM_LIVING

    def bedroom_state(self, eid: str, now: datetime | None = None) -> str:
        """A bedroom's own selector: follow_house / sleeping / awake. 2.25.0: a choice stays until
        it is changed (by hand or by an automation); Power Controller no longer switches it back
        to follow_house when the house reaches the same state or after 12 h."""
        rs = self.room_state.get(eid)
        if not rs or rs.get("state") not in (ROOM_SLEEPING, ROOM_AWAKE):
            return ROOM_FOLLOW
        return rs["state"]

    def bedroom_state_or_none(self, eid: str) -> str | None:
        """What someone chose on the bedroom's own selector; None = it follows the house (or no bedroom)."""
        rs = self.bedroom_state(eid) if self.room_type(eid) == ROOM_BEDROOM else ROOM_FOLLOW
        return None if rs == ROOM_FOLLOW else rs

    def has_own_schedule(self, eid: str) -> bool:
        """The device follows a schedule of its own or a Home Assistant schedule helper (the same test as the
        plan's: a helper that cannot be read does not count)."""
        return self.schedules.for_device(eid) is not None or self.device_cfg(eid).get(CONF_SCHEDULE_ENTITY) in self._sched_masks

    def room_state_now(self, eid: str) -> str:
        """Occupancy state that counts for this room right now (bedroom: its own selector)."""
        house = self.occupancy_state_now()
        if self.room_type(eid) != ROOM_BEDROOM:
            return house
        return room_effective_state(house, self.bedroom_state(eid))

    async def async_set_bedroom_state(self, eid: str, state: str) -> None:
        if state not in ROOM_STATES:
            raise ValueError(state)
        if state == ROOM_FOLLOW:
            self.room_state.pop(eid, None)
        else:
            self.room_state[eid] = {"state": state, "since": dt_util.now().isoformat()}
        await self.async_settings_changed(reprice=False, immediate=True)

    async def async_booking_release(self) -> bool:
        """2.25.6: end a manual change – Mode / Arrival / Departure follow the booking calendar again
        at once (what the calendar says now: the stay in progress, or Away until the next arrival).
        False without a booking calendar."""
        if not self.booking_entity():
            return False
        self.booking_override = False
        self._booking_sig = None                     # apply the calendar's state now, not at the next boundary
        self._apply_booking(dt_util.now())           # no-op until the calendar has been read; the next read applies it
        await self.async_settings_changed(immediate=True)
        return True

    async def async_clear_time(self, which: str) -> None:
        """2.20.1: empty the arrival and/or departure time (a datetime entity cannot be set to
        'no value' with datetime.set_value)."""
        self.booking_manual_change()
        if which in ("arrival", "both"):
            self.arrival_time = None
        if which in ("departure", "both"):
            self.departure_time = None
        await self.async_settings_changed()

    async def async_set_occupancy(self, state: str) -> None:
        if state not in OCC_SELECT_OPTIONS:
            raise ValueError(state)
        self.occupancy_selected = state
        await self.async_settings_changed(immediate=True)

    # ------------------------------------------------------------------ energy price lists (2.16.0)
    def price_lists_payload(self, kind: str = "energy") -> dict[str, Any]:
        pe = self.price_engine
        sched = pe.supplier_lists if kind == "supplier" else pe.price_lists
        today = dt_util.now().date()
        return {"kind": kind, "lists": sched.to_list(), "active_id": sched.version_for(today).id,
                "price_model": pe.price_model.value, "vat_percent": pe.vat_percent}

    async def async_price_list_action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        """From the panel's Settings → Prices: save / add / delete an energy (Norgespris /
        strømstøtte) or supplier (mark-up / monthly fee) list."""
        kind = "supplier" if data.get("kind") == "supplier" else "energy"
        pl = self.price_engine.supplier_lists if kind == "supplier" else self.price_engine.price_lists
        if action == "save":
            errors = pl.update(str(data.get("list_id")), dict(data.get("data") or {}))
            if errors:
                raise ValueError(" ".join(errors))
        elif action == "add":
            try:
                new = pl.add(str(data.get("valid_from")), data.get("name") or (
                    f"Supplier agreement from {data.get('valid_from')}" if kind == "supplier" else None))
            except ValueError as err:
                raise ValueError(str(err) if "already" in str(err) else "Valid from must be a date") from err
            await self.async_settings_changed()
            return {**self.price_lists_payload(kind), "new_id": new.id}
        elif action == "delete":
            pl.remove(str(data.get("list_id")))
        else:
            raise ValueError(f"Unknown action {action!r}")
        await self.async_settings_changed()
        return self.price_lists_payload(kind)

    # ------------------------------------------------------------------ presence input_text (2.15.2)
    def _presence_value(self) -> str | None:
        eid = self._hub_cfg().get(CONF_PRESENCE_ENTITY)
        st = self.hass.states.get(eid) if eid else None
        if st is None or st.state in ("unknown", "unavailable"):
            return None
        return st.state

    @callback
    def _handle_presence_event(self, event: Event) -> None:
        new, old = event.data.get("new_state"), event.data.get("old_state")
        if new is None or new.state in ("unknown", "unavailable"):
            return
        if old is not None and old.state == new.state:
            return                       # attribute change only
        self.presence.remember(new.state)
        self.schedule_save()
        if self.presence.auto:
            self.hass.async_create_task(self.async_apply_presence(new.state))
        else:
            self.async_update_listeners()

    async def async_apply_presence(self, value: str) -> dict[str, str]:
        """Set Mode / Occupancy for an input_text value (Auto change). Returns what changed."""
        hits = self.presence.match(value)
        changed: dict[str, str] = {}
        mode = hits.get("mode")
        if mode and mode != self.mode.value:
            self.booking_manual_change()
            self._auto_mode_change(GridMode(mode), f"your presence input says {value!r}")
            if self.mode == GridMode.HOME:
                self._end_trip(dt_util.now())
            changed["mode"] = mode
        occ = hits.get("occupancy")
        if occ and occ in OCC_SELECT_OPTIONS and occ != self.occupancy_selected:
            self.occupancy_selected = occ
            changed["occupancy"] = occ
        self.presence_last = {"value": value, "ts": dt_util.now().isoformat(), "matched": hits, "changed": changed}
        if changed:
            _LOGGER.info("Presence %r: %s", value, ", ".join(f"{k} -> {v}" for k, v in changed.items()))
            await self.async_settings_changed(immediate=True)
        else:
            self.async_update_listeners()
        return changed

    def presence_payload(self) -> dict[str, Any]:
        eid = self._hub_cfg().get(CONF_PRESENCE_ENTITY)
        value = self._presence_value()
        return {"entity": eid, "value": value, "auto": self.presence.auto, "source": self.presence.source,
                "scheduled": self.occupancy_scheduled_now(),
                "map": self.presence.to_dict()["map"], "seen": list(self.presence.seen),
                "options": {k: [[o, label] for o, label in v.items()] for k, v in PRESENCE_SELECTORS.items()},
                "matches": self.presence.match(value) if value is not None else {},
                "current": {"mode": self.mode.value, "occupancy": self.occupancy_selected},
                "last": self.presence_last}

    async def async_presence_action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        """From the panel's Settings → Presence: set_states / auto / source (2.25.0)."""
        if action == "set_states":
            self.presence.set_states(str(data.get("selector")), str(data.get("option")), list(data.get("states") or []))
        elif action == "auto":
            self.presence.auto = bool(data.get("value"))
        elif action == "source":
            self.presence.set_source(str(data.get("value")))
            if self.presence.source == SOURCE_SCHEDULE:
                self._occ_sched_last = None              # take the schedule's state at once
                if self._follow_schedule():
                    await self.async_settings_changed(immediate=True)
        else:
            raise ValueError(f"Unknown action {action!r}")
        self.schedule_save()
        value = self._presence_value()
        if self.presence.auto and value is not None:
            # turning Auto change on (or adding a state) applies the input_text's current value at once
            await self.async_apply_presence(value)
        return self.presence_payload()

    async def async_set_home_office(self, day, enabled: bool) -> None:
        """Quick override: e.g. 'tomorrow I work from home'. Replans immediately."""
        self.occupancy.set_home_office(day, enabled)
        await self.async_settings_changed()

    async def async_set_home_office_weekdays(self, weekdays: list[str]) -> None:
        self.occupancy.home_office_weekdays = list(weekdays)
        await self.async_settings_changed()

    def _workday_mask(self, start: datetime) -> list[bool]:
        st = self.hass.states.get(self._hub_cfg().get(CONF_WORKDAY_SENSOR) or "binary_sensor.workday_sensor")
        override = (st.state == "on") if st and st.state in ("on", "off") else None
        return build_workday_mask(start, PLANNING_HORIZON_HOURS, override)

    # ------------------------------------------------------------------
    # Loop 1: prices & billing
    # ------------------------------------------------------------------
    @callback
    def _handle_daily_price_update(self, _now: datetime) -> None:
        self.hass.async_create_task(self._async_reprice_and_replan())

    @callback
    def _handle_nordpool_event(self, event: Event) -> None:
        new = event.data.get("new_state")
        if new is None:
            return
        tomorrow = new.attributes.get("raw_tomorrow") or new.attributes.get("tomorrow") or []
        if len(tomorrow) != self._last_tomorrow_len:
            self._last_tomorrow_len = len(tomorrow)
            self.hass.async_create_task(self._async_reprice_and_replan())

    async def _async_reprice_and_replan(self) -> None:
        await self.async_run_price_update()
        await self.async_run_planner()

    @callback
    def _handle_hour_tick(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    @callback
    def _handle_month_reconcile(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_rebuild_month_from_statistics())

    def _record_outdoor_hour(self, hour_ts: datetime) -> None:
        """Daily mean outdoor temperature for the spot forecast's temperature effect (2.19.0)."""
        t = self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR))
        if t is None:
            return
        day = hour_ts.date()
        if self._outdoor_day[0] != day:
            self._outdoor_day = (day, 0.0, 0)
        _, total, n = self._outdoor_day
        self._outdoor_day = (day, total + t, n + 1)
        self.price_engine.record_outdoor_mean(day, (total + t) / (n + 1))

    def _hour_price(self, ts: datetime, month_kwh_before: float) -> float:
        """All-in price incl. VAT for a past or current hour (spot from the stored history)."""
        pe = self.price_engine
        spot = pe._history_price(ts)
        if spot is None and self.price_series and self.price_series.timestamps:
            i = int((ts - self.price_series.timestamps[0]).total_seconds() // 3600)
            if 0 <= i < len(self.price_series.raw_spot_72h):
                spot = self.price_series.raw_spot_72h[i]
        if spot is None:
            spot = pe.price_list(ts.date()).norgespris_nok
        energy = pe.energy_price_after_support(float(spot), float(month_kwh_before), ts.date())
        grid, fee, _ = pe.grid_price_at(ts, self.is_workday(ts.date()))
        return (energy + pe.supplier_list(ts.date()).supplier_markup_nok + grid + fee) * (1 + pe.vat_percent / 100.0)

    async def _async_meter_hour_stats(self, start: datetime, end: datetime) -> list[tuple[datetime, float]] | None:
        """Hourly energy (kWh) of the total import meter from the recorder's statistics."""
        meter = self._hub_cfg().get(CONF_MONTHLY_ENERGY_SENSOR)
        if not meter:
            return None
        return await self._async_hour_stats(meter, start, end)

    async def _async_operator_hour_stats(self, start: datetime, end: datetime) -> dict[datetime, float]:
        """2.23.0: the grid operator's hourly values (e.g. the Elvia integration's statistics), {} without."""
        sid = str(self._hub_cfg().get(CONF_OPERATOR_STATISTIC) or "").strip()
        if not sid:
            return {}
        rows = await self._async_hour_stats(sid, start, end) or []
        return {ts: kwh for ts, kwh in rows}

    async def _async_hour_stats(self, meter: str, start: datetime, end: datetime) -> list[tuple[datetime, float]] | None:
        """Hourly change of a long-term statistic (an entity's, or an external one like ``elvia:…``) in kWh."""
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import statistics_during_period
        except ImportError:
            return None
        try:
            res = await get_instance(self.hass).async_add_executor_job(
                statistics_during_period, self.hass, dt_util.as_utc(start), dt_util.as_utc(end),
                {meter}, "hour", None, {"change"})
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Could not read statistics for %s", meter, exc_info=True)
            return None
        rows = (res or {}).get(meter) or []
        st = self.hass.states.get(meter)
        unit = str(st.attributes.get("unit_of_measurement", "")).strip() if st else ""
        if st is None:                             # an external statistic: its unit is in the metadata
            try:
                from homeassistant.components.recorder.statistics import get_metadata
                meta = await get_instance(self.hass).async_add_executor_job(
                    lambda: get_metadata(self.hass, statistic_ids={meter}))
                unit = str(((meta or {}).get(meter) or (None, {}))[1].get("unit_of_measurement") or "").strip()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("No metadata for %s", meter, exc_info=True)
        factor = {"Wh": 0.001, "MWh": 1000.0}.get(unit, 1.0)
        out = []
        for r in rows:
            ts = r.get("start")
            if isinstance(ts, (int, float)):
                ts = dt_util.utc_from_timestamp(ts)
            elif isinstance(ts, str):
                ts = dt_util.parse_datetime(ts)
            if ts is None or r.get("change") is None:
                continue
            out.append((dt_util.as_local(ts), max(0.0, float(r["change"]) * factor)))
        return out

    async def async_peak_override(self, action: str, day: str | None = None, kwh: float | None = None) -> dict:
        """2.23.0: correct a finished day's peak this month (e.g. with the grid operator's value after a
        meter outage), or go back to the measured value. Returns the peaks table."""
        pe = self.price_engine
        now = dt_util.now()
        month = now.strftime("%Y-%m")
        if action != "list":
            if not day:
                raise ValueError("day is needed")
            try:
                d = date.fromisoformat(str(day)[:10])
            except ValueError as err:
                raise ValueError(f"Not a date: {day}") from err
            if d.strftime("%Y-%m") != month or d >= now.date():
                raise ValueError("Only finished days of the current month can be corrected")
            key = d.isoformat()
            if action == "set":
                limit = max_hour_kwh_for_fuse(self.limiters.internal_limit_a)
                if kwh is None or not 0.0 <= float(kwh) <= limit:
                    raise ValueError(f"The peak must be between 0 and {limit:.1f} kWh")
                pe.set_peak_override(key, float(kwh), month)
                _LOGGER.info("Daily peak %s corrected to %.3f kWh (measured %s)", key, float(kwh), pe.measured_peaks.get(key))
            elif action == "clear":
                pe.set_peak_override(key, None, month)
                _LOGGER.info("Daily peak %s back to the measured value", key)
            else:
                raise ValueError(f"Unknown action {action}")
            self.schedule_save()
            self.hass.async_create_task(self.async_run_planner())      # the hour allowance may change
            self.async_set_updated_data(self._build_state_snapshot())
        return self.daily_peaks_payload()

    # ------------------------------------------------------------------ high hour after a meter outage (2.27.0)
    def _update_meter_watch(self, now: datetime, power_kw: float | None, hour_kwh: float | None) -> None:
        cfg = self._hub_cfg()
        for key, conf, value in (
                ("total", CONF_MONTHLY_ENERGY_SENSOR, self._read_float(cfg.get(CONF_MONTHLY_ENERGY_SENSOR))),
                ("hour", CONF_HOUR_ENERGY_SENSOR, hour_kwh), ("power", CONF_ACTIVE_POWER_SENSOR, power_kw)):
            if cfg.get(conf):
                self.meter_watch[key].update(now, value)
            elif self.meter_watch[key].last_ok is not None:      # the sensor was removed from the settings
                self.meter_watch[key] = MeterWatch(cumulative=self.meter_watch[key].cumulative)

    def _own_hour_uncertain(self, closed: ClosedHour, now: datetime) -> bool:
        """Was the sensor behind Power Controller's own hour value out during that hour? A utility-meter
        helper stays available when its source is gone and then gets all of it at once."""
        keys = ("hour", "total") if closed.source == "hour_sensor" else ("power",)
        return any(self.meter_watch[k].affects(closed.hour_start, now) for k in keys)

    def _hour_check_limit(self) -> float:
        return max(0.2, self.price_engine.active_tariff_kw - self.price_engine.buffer_kwh)

    def _prune_hour_checks(self, now: datetime) -> None:
        """The top-3 starts again every month, and so do the questions and answers."""
        month = now.strftime("%Y-%m")
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        self.hour_checks = [x for x in self.hour_checks if x["hour"][:7] == month]
        self.hour_decisions = {k: v for k, v in self.hour_decisions.items() if k[:7] == month}
        self.own_uncertain = {h for h in self.own_uncertain if h >= hour_key(start)}
        for w in self.meter_watch.values():
            w.prune(start)

    def pending_hour_checks(self) -> list[dict]:
        """Hours that wait for the user. A day whose peak was corrected by hand is already settled."""
        done = self.price_engine.peak_overrides
        return [x for x in self.hour_checks if x.get("decision") is None and x["hour"][:10] not in done]

    def daily_peaks_payload(self) -> dict[str, Any]:
        return {**self.price_engine.peaks_table(), "hour_check_limit_kwh": round(self._hour_check_limit(), 2),
                "hour_checks": [dict(x) for x in self.pending_hour_checks()]
                + [dict(x) for x in self.hour_checks if x.get("decision")]}

    async def async_hour_check(self, action: str, hours: list[str]) -> dict[str, Any]:
        """The user's answer: ``hour_ok`` (the value is right), ``hour_wrong`` or ``hour_reset`` (ask again).
        The month is rebuilt, so a higher step is only proposed when the confirmed peaks point to it."""
        rows = {x["hour"]: x for x in self.hour_checks}
        known = [h for h in hours if h in rows]
        if not known:
            raise ValueError("That hour is not waiting for an answer")
        now = dt_util.now()
        for h in known:
            if action == "hour_reset":
                self.hour_decisions.pop(h, None)
                rows[h]["decision"] = None
            elif action in ("hour_ok", "hour_wrong"):
                dec = "confirmed" if action == "hour_ok" else "rejected"
                self.hour_decisions[h] = {"decision": dec, "kwh": rows[h]["kwh"], "ts": now.isoformat()}
                rows[h]["decision"] = dec
            else:
                raise ValueError(f"Unknown action {action}")
            _LOGGER.info("Hour %s (%.2f kWh, after a meter outage): %s", h, rows[h]["kwh"], action)
        await self.async_rebuild_month_from_statistics()
        self.schedule_save()
        self.hass.async_create_task(self.async_run_planner())          # the hour allowance may change
        self.async_set_updated_data(self._build_state_snapshot())
        return self.daily_peaks_payload()

    async def async_rebuild_month_from_statistics(self) -> None:
        """Month to date, daily peaks, top-3 and Norgespris from the meter's recorder statistics.
        Runs at start-up and a few minutes after every hour, so restarts and missed hours heal."""
        now = dt_util.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        hours = await self._async_meter_hour_stats(month_start, now)
        trusted = {}
        for k, v in self.own_hours.items():
            ts = dt_util.parse_datetime(k)
            if ts is not None:
                trusted[dt_util.as_local(ts)] = float(v)
        if not hours:                    # without statistics a confirmed hour is only known from the answer
            for k, v in self.hour_decisions.items():
                if v.get("decision") == "confirmed":
                    trusted.setdefault(datetime.fromisoformat(k), float(v["kwh"]))
        operator = await self._async_operator_hour_stats(month_start, now)
        if not hours and not trusted and not operator:
            self.month_source = {"source": "live", "reason": "no recorder statistics for the meter"}
            return
        summary = rebuild_month(self.price_engine, hours or [], self._hour_price, now,
                                max_hour_kwh=max_hour_kwh_for_fuse(self.limiters.internal_limit_a),
                                trusted=trusted, operator=operator,
                                suspect_above=self._hour_check_limit(), outage=self.meter_watch["total"].hours,
                                own_uncertain=self.own_uncertain, decisions=self.hour_decisions)
        self.hour_checks = summary.pop("hour_checks")
        if summary.get("operator_diffs"):
            self.operator_diffs = summary["operator_diffs"]
            _LOGGER.info("Grid operator's values differ from the meter in %d hour(s) this month – the operator's "
                         "values are used: %s", len(self.operator_diffs), self.operator_diffs[-5:])
        else:
            self.operator_diffs = []
        if summary.get("corrected_hours"):
            _LOGGER.warning("Meter statistics: %s implausible hour(s) corrected (max %.1f kWh/h): %s",
                            summary["corrected_hours"], summary["max_hour_kwh"],
                            {k: summary[k] for k in ("replaced_by_measured", "spread_from", "excluded_from_peaks")})
        self.month_source = {"source": "statistics", **summary, "rebuilt": now.isoformat()}
        self.schedule_save()
        self.async_set_updated_data(self._build_state_snapshot())

    @callback
    def _handle_price_check(self, _now: datetime) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    # ------------------------------------------------------------------ notifications
    def _tomorrow_prices_missing(self, now: datetime) -> bool:
        if now.hour < 15:
            return False
        st = self.hass.states.get(self._hub_cfg().get(CONF_NORDPOOL_SENSOR) or "")
        if st is None:
            return True
        tom = st.attributes.get("raw_tomorrow") or st.attributes.get("tomorrow") or []
        return len([x for x in tom if x is not None]) < 23

    def _notification_conditions(self, now: datetime) -> dict[str, dict]:
        """Every error / early warning that is true right now (see notifier.EVENTS)."""
        c: dict[str, dict] = {}
        name = lambda eid: self.device_entries[eid].title if eid in self.device_entries else eid  # noqa: E731
        if self.safe_mode_active:
            c["safe_mode"] = {"message": ("The grid power sensor has not updated. " if not self.safe_mode_sensor_ok else
                                          "The grid power sensor is back, but safe mode is held to the end of the hour. ")
                              + "Power Controller limits the house to the safe-mode budget. Check the meter/HAN reader."}
        adv = self.step_advice or {}
        if adv.get("verdict") == "worth_it" and not adv.get("accepted_kw") and adv.get("ts", "")[:10] == now.date().isoformat():
            kw = adv["next_kw"]
            c[f"step_advice:{now:%Y-%m}"] = {
                "message": (f"With the {kw:g} kW step the plan would save about {adv['saving_rest_of_month_nok']:.0f} NOK "
                            f"for the rest of the month ({adv['saving_avg_day_nok']:.0f} NOK/day), while the step costs "
                            f"{adv['extra_cost_nok']:.0f} NOK more this month. Accept it for this month, or ignore."),
                "actions": [{"action": f"{ACTION_ACCEPT_ADVICE}|{kw:g}", "title": f"Accept {kw:g} kW"}]}
        # 2.29.0: Mode changed by itself. Kept until the quiet hours are over, so the message is not lost
        if self.auto_mode:
            ts = datetime.fromisoformat(self.auto_mode["ts"])
            key = f"mode_changed:{ts:%Y%m%d%H%M%S}"
            if key in self.notifier.last_sent:                # sent once: remembered, as a cleared key is re-armed
                self.auto_mode.setdefault("sent", self.notifier.last_sent[key].isoformat())
            sent = self.auto_mode.get("sent")
            since, keep = (datetime.fromisoformat(sent), 0.5) if sent else (ts, 12)
            if now - since < timedelta(hours=keep):
                c[key] = {"message": self.auto_mode["text"]}
        c.update(self._target_conditions(now))
        for eid, (ts, text) in list(self._mode_restored.items()):
            if (now - ts).total_seconds() < 1800:
                c[f"climate_restored:{eid}"] = {"message": text}
        for eid, ts in list(self._ocpp_rejected.items()):
            if (now - ts).total_seconds() < 1800:
                c[f"ocpp_rejected:{eid}"] = {"message": f"{name(eid)}: the charger did not accept the charging current "
                                             "(ocpp.set_charge_rate) during charging. Charging may not follow the plan – "
                                             "check the OCPP integration/log."}
        for eid, until in list(self._relay_backoff.items()):
            if now < until:
                ent = self.device_cfg(eid).get(CONF_TARGET_ENTITY) if eid in self.device_entries else eid
                c[f"relay_conflict:{eid}"] = {"message": (
                    f"{name(eid)}: {ent} was switched back {len(self._relay_foreign.get(eid, []))} times within an hour by "
                    "something other than Power Controller – an automation, a thermostat helper (e.g. Generic "
                    "Thermostat) or the device itself. Two controllers on one relay wear it out, so Power Controller "
                    f"leaves it alone until {dt_util.as_local(until):%H:%M}. Remove the other control, or set the "
                    "device to Uncommitted.")}
        for eid, (ts, why) in list(self._ev_pause_failed.items()):
            if (now - ts).total_seconds() < 1800:
                c[f"ev_pause_failed:{eid}"] = {"message": (
                    f"{name(eid)}: the charger {why} when charging had to pause"
                    f"{' (safe mode)' if self.safe_mode_active else ''}. Power Controller switched Charge Control "
                    "off at " f"{dt_util.as_local(ts):%H:%M} – the session ended. It starts a new one when charging "
                    "is planned again. Check the charger and the OCPP integration if this repeats.")}
        # 2.23.0: the grid operator's values replaced meter hours that differed (one message per day)
        recent: dict[str, list[dict]] = {}
        for x in self.operator_diffs:
            day = x["hour"][:10]
            if day >= (now - timedelta(days=3)).date().isoformat():
                recent.setdefault(day, []).append(x)
        for day, rows in recent.items():
            fmt = lambda r: (f"{r['hour'][11:16]} meter {'–' if r['meter_kwh'] is None else format(r['meter_kwh'], '.2f')}"  # noqa: E731
                             f" / operator {r['operator_kwh']:.2f} kWh")
            c[f"operator_diff:{day}"] = {"message": (
                f"Your meter differed from the grid operator's values on {day} in {len(rows)} hour(s): "
                + "; ".join(fmt(r) for r in rows[:4]) + ("; …" if len(rows) > 4 else "")
                + ". Power Controller uses the operator's values (they are what you are billed for). "
                  "Check the meter / HAN reader if this repeats.")}
        # 2.27.0: a high hour after a meter outage waits for the user. One message per day; it comes when the
        # hour has its value from the statistics (minute 6), not the first estimate.
        checks: dict[str, list[dict]] = {}
        for x in self.pending_hour_checks():
            if now >= datetime.fromisoformat(x["hour"]) + timedelta(minutes=70):
                checks.setdefault(x["hour"][:10], []).append(x)
        for day, rows in checks.items():
            last = max(rows, key=lambda r: datetime.fromisoformat(r["hour"]))["hour"]
            c[f"hour_check:{last}"] = {
                "message": (f"After the meter was unavailable, {day} has "
                            + "; ".join(f"{r['hour'][11:16]} with {r['kwh']:.2f} kWh" for r in rows[:4])
                            + ("; …" if len(rows) > 4 else "")
                            + f". That is above the capacity step minus buffer ({self._hour_check_limit():.2f} kWh) and "
                              "unlikely – it may be the energy of several hours. Check it in the grid operator's app. "
                              "Until you answer it does not count towards the capacity step."),
                "actions": [{"action": f"{ACTION_HOUR_OK}|{last}", "title": "Value is correct"},
                            {"action": f"{ACTION_HOUR_WRONG}|{last}", "title": "Value is wrong"}]}
        for eid, ts in list(self._ev_start_failed.items()):
            if (now - ts).total_seconds() < 1800:
                c[f"ev_start_failed:{eid}"] = {"message": f"{name(eid)}: Charge Control was switched on {EV_START_MAX_TRIES} times, "
                                               "but the charger did not start charging. Is the car ready (not full, no "
                                               "schedule in the car)? Power Controller tries again later."}
        for eid, since in list(self._pipe_crit_since.items()):
            d = self.device_cfg(eid) if eid in self.device_entries else {}
            if d and self.pipe_temp(d) is not None and (now - since).total_seconds() >= pipe_heating.CRITICAL_WARN_S:
                why = ("the switching limit is used up" if self._pipe_held.get(eid) else
                       "the capacity step has no room" if self._pipe_want.get(eid) else "it is not switched on")
                c[f"pipe_frost:{eid}"] = {"message": (
                    f"{name(eid)}: the pipe is {self.pipe_temp(d):.1f} °C – below the critical "
                    f"{self.pipe_cfg(d)['critical_c']:g} °C – and the heating cable has been off since "
                    f"{dt_util.as_local(since):%H:%M} ({why}). Power Controller does not go over the capacity step "
                    "for it. Check the cable, or switch it on by hand.")}
        for eid, since in list(self._pipe_behind_since.items()):          # 2.30.1: without a pipe thermometer
            if eid in self.device_entries and (now - since).total_seconds() >= pipe_heating.OWED_WARN_S:
                a = self.pipe_attributes(eid, self.device_cfg(eid), now)
                why = ("the switching limit is used up" if self._pipe_held.get(eid) else
                       "the capacity step has no room" if self._pipe_want.get(eid) else "it is not switched on")
                c.setdefault(f"pipe_frost:{eid}", {"message": (
                    f"{name(eid)}: the cable should be on {a['pipe_hours_per_day']:.1f} h a day at "
                    f"{a['pipe_t_eff']:.1f} °C, but it is off and {a['pipe_owed_h']:.1f} h behind ({why}). "
                    "The missing heat is given as soon as possible. Check the cable, or switch it on by hand.")})
        c.update(self._limiter_conditions(now))
        if self.plan_result.solver == "fallback" or self._plan_failed:
            c["plan_fallback"] = {"message": "The optimiser failed; a simple fallback plan is used. See the log."}
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            dtype = d.get(CONF_DEVICE_TYPE)
            if dtype == DeviceType.CLIMATE_HOTWATER:
                h = self.hotwater_health(eid, now)
                if h["safe_mode"]:
                    c[f"hw_safe_mode:{eid}"] = {"message": (
                        f"{name(eid)}: the tank temperature has not been reported for "
                        f"{h['temp_silent_s'] / 3600:.1f} h. The heater is kept on (nominal temperature) until a "
                        "new reading arrives – the last value is not the real water temperature. Check the sensor.")}
                elif h["temp_dead"] or h["switch_dead"]:
                    what = " and ".join(x for x, bad in (("the tank temperature sensor", h["temp_dead"]),
                                                         ("the switch", h["switch_dead"])) if bad)
                    mins = max(h["temp_silent_s"] if h["temp_dead"] else 0, h["switch_silent_s"] if h["switch_dead"] else 0) / 60
                    tail = (" Safe mode (heating regardless) starts after 2 h without a temperature."
                            if h["temp_dead"] else " Power Controller cannot switch the heater.")
                    c[f"hw_sensor_dead:{eid}"] = {"message": f"{name(eid)}: {what} has not reported for {mins:.0f} min.{tail}"}
            dead = self.device_dead(eid, now) if dtype != DeviceType.CLIMATE_HOTWATER else []
            if dead:
                ctl = any(label in ("the heater", "Charge Control", "the switch") for label, _s, _u in dead)
                tail = (" Power Controller cannot control it – check the device, its integration or the network."
                        if ctl else " Power Controller plans and measures with the last value it got – check the sensor.")
                c[f"device_dead:{eid}"] = {"message": f"{name(eid)}: " + " ".join(self._dead_text(dead)) + tail}
            if not self.committed.get(eid):
                continue
            if dtype in (DeviceType.CLIMATE_HEATING, DeviceType.CLIMATE_HOTWATER):
                cmd = self.commanded_setpoint.get(eid)
                target_ent = d.get(CONF_TARGET_ENTITY) or ""
                st = self.hass.states.get(target_ent)
                cur = st.attributes.get("temperature") if st else None
                try:
                    step = float((st.attributes.get("target_temp_step") if st else None) or 0.5)
                    bad = cmd is not None and cur is not None and abs(float(cur) - float(cmd)) > max(0.6, step + 0.1)
                except (TypeError, ValueError):
                    bad = False
                err = self._climate_error.get(eid)
                if err:
                    c[f"setpoint_ignored:{eid}"] = {"message": f"{name(eid)} ({target_ent}) rejected the setpoint: {err}"}
                elif bad:
                    since = self._setpoint_mismatch_since.setdefault(eid, now)
                    if (now - since).total_seconds() >= 900:
                        mode = st.attributes.get("preset_mode") if st else None
                        extra = f" Preset: {mode}." if mode and str(mode).lower() not in ("none", "manual", "comfort") else ""
                        c[f"setpoint_ignored:{eid}"] = {"message": (
                            f"{name(eid)} ({target_ent}): Power Controller set {float(cmd):.1f} °C and the device accepted "
                            f"it, but it now reports {float(cur):.1f} °C (15 min).{extra} Something else changes it back – "
                            "the device's own schedule or eco/away preset, window detection, or another automation.")}
                else:
                    self._setpoint_mismatch_since.pop(eid, None)
            if dtype == DeviceType.EV_CHARGER and self.ev_plugged_in(d):
                unmet = float(self.plan_result.unmet.get(eid) or 0.0)
                min_unmet = float(self.plan_result.ev_min_unmet.get(eid) or 0.0)
                if unmet > 0.5 or min_unmet > 0.5:
                    what = f"minimum SoC ({min_unmet:.1f} kWh short)" if min_unmet > 0.5 else f"target ({unmet:.1f} kWh short)"
                    c[f"ev_unmet:{eid}"] = {"message": f"{name(eid)} will not reach its {what} within the capacity step"
                                                       + (f" and the car's own charge timer ({ev_car.window_text(win)})"
                                                          if (win := self.ev_timer_window(eid, d)) else "") + ".",
                                            "actions": [{"action": f"{ACTION_PRIORITY_NOW}|{eid}", "title": "Priority now"}]}
        if self._tomorrow_prices_missing(now):
            c["prices_missing"] = {"message": "Nord Pool prices for tomorrow are not available yet. The plan uses a forecast."}
        minutes = now.minute + now.second / 60.0
        committed_live = sum(self.get_device_live_power_kw(e) for e in self.device_entries if self.committed.get(e)
                             and (e in self._appl_rate or self.device_cfg(e).get(CONF_DEVICE_TYPE) != DeviceType.APPLIANCE))
        rest = self.energy_this_hour_kwh + max(0.0, self.grid_power_kw - committed_live
                                               - self.short_run_kw) * (60.0 - minutes) / 60.0
        if minutes >= 15 and rest > self.hour_allowance_kwh + 0.05:
            c["hour_over"] = {"message": f"Even with all controlled devices off this hour ends at ≈ {rest:.2f} kWh "
                              f"(allowed {self.hour_allowance_kwh:.2f}). Turn off something that is not controlled."}
        pending = self.price_engine.pending_tariff_kw
        if pending > 0:
            key = f"step_pending:{now:%Y-%m}"
            c[key] = {"message": self._step_pending_text(),
                      "actions": [{"action": f"{ACTION_ACCEPT_STEP}|{pending:g}", "title": f"Accept {pending:g} kW step"},
                                  {"action": f"{ACTION_IGNORE}|{key}", "title": "Keep current step"}]}
        if self.limiters.oa.any_limiting():
            c["phase_limiting"] = {"message": "A phase has been over its rated current too long; power is being reduced."}
        if self.price_engine.price_model == PriceModel.NORGESPRIS:
            np_st = self.price_engine.norgespris_status(now, self.energy_this_hour_kwh)
            if np_st.get("projected_reach_date"):
                c[f"norgespris_volume:{now:%Y-%m}"] = {"message": f"At the current use the Norgespris volume runs out on "
                                                        f"{np_st['projected_reach_date']} (≈ {np_st['remaining_kwh']:.0f} kWh left). "
                                                        "Above it energy is billed at spot price."}
        return c

    def _lasting(self, key: str, true_now: bool, now: datetime, minutes: float) -> bool:
        """The condition has been true without a break for ``minutes``."""
        if not true_now:
            self._lasting_since.pop(key, None)
            return False
        return (now - self._lasting_since.setdefault(key, now)).total_seconds() >= minutes * 60

    def _no_power(self, eid: str, d: dict[str, Any]) -> bool:
        """Its power sensor says that the device draws nothing."""
        kw, src = self.device_power(eid)
        return src == "measured" and kw < max(0.03, 0.03 * float(d.get(CONF_NOMINAL_POWER_KW) or 1.0))

    def _target_conditions(self, now: datetime) -> dict[str, dict]:
        """2.29.0: rooms and tanks that will not reach, or do not reach, their temperature – and heaters
        that were told to heat but draw no power."""
        c: dict[str, dict] = {}
        problems: dict[str, str] = {}
        if self.startup_wait:
            return c
        tol = max(0.0, float(self.control.comfort_tolerance_c))
        spp, slot = max(1, self.plan_spp), self.slot_idx(now)
        zones_done: set[str] = set()
        at = lambda s: dt_util.as_local(self.plan_start + timedelta(hours=s / spp))  # noqa: E731
        for eid, entry in self.device_entries.items():
            d = self.device_cfg(eid)
            dtype = d.get(CONF_DEVICE_TYPE)
            if not self.committed.get(eid) or dtype not in (DeviceType.CLIMATE_HEATING, DeviceType.CLIMATE_HOTWATER):
                continue
            target_ent = d.get(CONF_TARGET_ENTITY) or ""
            st = self.hass.states.get(target_ent)
            wants = False
            if dtype == DeviceType.CLIMATE_HEATING:
                zid = d.get(CONF_ZONE_ID) or "default_zone"
                held = bool(self.open_windows(self.zone_outer_sensors(zid)))
                room = self._read_float(d.get(CONF_ROOM_TEMP_SENSOR))
                try:         # 2.30.1: a floor thermostat may show the air, but it switches on its floor sensor
                    own = self.floor_temp_c(eid) if self.is_floor(eid) else st.attributes["current_temperature"] if st else None
                    wants = (st is not None and st.state not in ("off", "unknown", "unavailable")
                             and float(st.attributes["temperature"]) >= float(own) + 1.5)
                except (KeyError, TypeError, ValueError):
                    wants = False
                targets = self.plan_slots.targets.get(eid) or []
                temps = self.plan_slots.predicted_temps.get(eid) or []
                if zid not in zones_done and self.plan_start is not None and not self.floor_in_room(eid):
                    zones_done.add(zid)
                    zname = self.zone_name(zid)
                    miss = next(((s, tg) for s, tg in self.plan_slots.comfort_starts.get(eid, [])
                                 if slot < s <= slot + 24 * spp and s - 1 < len(temps)
                                 and float(temps[s - 1]) < tg - tol - 0.5), None)
                    if self._lasting(f"plan:{zid}", miss is not None, now, 15) and miss:
                        s, tg = miss
                        ok_at = next((i for i in range(s, len(temps)) if float(temps[i]) >= tg - tol), None)
                        problems[zid] = "cold"
                        c[f"room_unmet:{zid}"] = {"message": (
                            f"{zname}: the plan expects {float(temps[s - 1]):.1f} °C at {at(s):%a %H:%M}, the target is "
                            f"{tg:.1f} °C. " + (f"It should be reached about {at(ok_at + 1):%a %H:%M}. " if ok_at is not None else "")
                            + "The heaters are not strong enough, or the capacity step has no room. More heating time, "
                              "a higher priority or a lower target helps.")}
                    # before an arrival the raised target is a wish the plan itself keeps an eye on
                    target = targets[slot] if slot < len(targets) and self.mode == GridMode.HOME else None
                    behind = (target is not None and room is not None and not held and room < float(target) - tol - 0.7)
                    if self._lasting(f"room:{zid}", behind, now, 90):
                        problems[zid] = "cold"
                        c[f"room_behind:{zid}"] = {"message": (
                            f"{zname}: {room:.1f} °C, but the target has been {float(target):.1f} °C for a while and the room has "
                            "been too cold for over 90 minutes."
                            + (f" {entry.title} draws no power." if self._no_power(eid, d) else "")
                            + (" Power is limited by the capacity step or a phase now." if self.warning_active else "")
                            + " Check the heater, open windows and the capacity step.")}
            else:
                water = self.water_temp_c(d, HOTWATER_SENSOR_WARN_S)
                low = self._read_float(d.get(CONF_MIN_TEMP_ENTITY)) or 50.0
                cold = water is not None and self.mode == GridMode.HOME and water < low - 3.0
                if target_ent.startswith("climate."):
                    try:
                        wants = (st is not None and st.state != "off" and water is not None
                                 and float(st.attributes["temperature"]) >= water + 5.0)
                    except (KeyError, TypeError, ValueError):
                        wants = False
                else:
                    wants = st is not None and st.state == "on" and water is not None and water < low
                if self._lasting(f"water:{eid}", cold, now, 60):
                    problems[eid] = "cold"
                    c[f"water_unmet:{eid}"] = {"message": (
                        f"{entry.title}: the water is {water:.0f} °C, below the minimum of {low:.0f} °C, and has been for over "
                        "an hour. Much hot water may have been used, the power is limited, or the element does not heat.")}
                text = self._tank_stop_text(eid, d, st, water, low, now)
                if text:
                    c[f"tank_stops:{eid}"] = {"message": f"{entry.title}: {text}"}
            if self._lasting(f"power:{eid}", wants and self._no_power(eid, d), now, 30):
                problems[eid] = "dead"
                c[f"no_response:{eid}"] = {"message": (
                    f"{entry.title} has been told to heat for 30 minutes but draws no power. Check the device, its fuse and "
                    "its own settings.")}
        self._target_problems = problems
        return c

    TANK_STOP_MARGIN_C = 1.5

    def _tank_stop_text(self, eid: str, d: dict[str, Any], st: Any, water: float | None, low: float, now: datetime) -> str | None:
        """2.30.1: the tank is told to heat, but its own thermostat (or cut-out) has stopped it below what Power
        Controller wants. Remembered until the water gets warmer than that or the settings ask for less."""
        nominal = self._read_float(d.get(CONF_NOMINAL_TEMP_ENTITY)) or 65.0
        legionella = self.legionella_cfg(d)[0]
        slots = self.plan_slots.legionella_slots.get(eid) or []
        wanted = legionella if self.slot_idx(now) in slots else nominal
        heating = st is not None and st.state not in ("off", "unknown", "unavailable")
        if heating and water is not None and not str(d.get(CONF_TARGET_ENTITY) or "").startswith("switch."):
            try:
                heating = float(st.attributes["temperature"]) >= water + 1.0
            except (KeyError, TypeError, ValueError):
                heating = False
        stopped = (water is not None and heating and low <= water < wanted - self.TANK_STOP_MARGIN_C and self._no_power(eid, d))
        if self._lasting(f"stop:{eid}", stopped, now, 20):
            self._tank_stop[eid] = max(water, self._tank_stop.get(eid, 0.0))
        at = self._tank_stop.get(eid)
        if at is None:
            return None
        goals = [f"{nominal:.0f} °C (nominal temperature)"] if nominal > at + self.TANK_STOP_MARGIN_C else []
        if d.get(CONF_WATER_TEMP_SENSOR) and legionella > at + self.TANK_STOP_MARGIN_C:
            goals.append(f"{legionella:.0f} °C (legionella)")
        if not goals or (water is not None and water > at + 2.0):
            self._tank_stop.pop(eid, None)
            return None
        return (f"the heater was switched on but drew no power for 20 minutes at {at:.0f} °C, so its own thermostat probably "
                f"stops it there. Power Controller wants {' and '.join(goals)}, and plans power that is never used. Raise the "
                "tank's own thermostat, or lower the temperatures in the device's settings.")

    async def _async_run_notifications(self, now: datetime) -> None:
        try:
            msgs = self.notifier.evaluate(self._notification_conditions(now), now)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Notification evaluation failed")
            return
        for msg in msgs:
            dev = msg["key"].partition(":")[2]
            if msg.get("resolved") and dev in self.device_entries:      # 2.23.0: name the device
                msg["message"] = f"{self.device_entries[dev].title}: {msg['message']}"
            elif msg.get("resolved") and dev in self.zones:
                msg["message"] = f"{self.zone_name(dev)}: {msg['message']}"
            _LOGGER.info("Power Controller %s: %s – %s", msg["level"], msg["title"], msg["message"])
            for call in self.notifier.service_calls(msg):
                await self._safe_call(*call)
        if msgs:
            self.schedule_save()

    @callback
    def _handle_notify_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if not action.startswith("PC_"):
            return
        kind, _, arg = action.partition("|")
        now = dt_util.now()
        if kind == ACTION_IGNORE and arg:
            self.notifier.snooze_today(arg, now)
            self.schedule_save()
        elif kind == ACTION_ACK and arg:
            if self.notifier.acknowledge(arg, now):
                self.schedule_save()
        elif kind in (ACTION_HOUR_OK, ACTION_HOUR_WRONG) and arg:
            # the message named the day's hours up to this one – a later hour was not in it
            hours = [x["hour"] for x in self.pending_hour_checks() if x["hour"][:10] == arg[:10]
                     and datetime.fromisoformat(x["hour"]) <= datetime.fromisoformat(arg)]
            if hours:
                self.hass.async_create_task(
                    self.async_hour_check("hour_ok" if kind == ACTION_HOUR_OK else "hour_wrong", hours))
        elif kind == ACTION_ACCEPT_ADVICE and arg:
            self.hass.async_create_task(self.async_step_advice_action("accept", float(arg)))
        elif kind == ACTION_ACCEPT_STEP:
            self.hass.async_create_task(self.async_capacity_step("accept"))
        elif kind == ACTION_PRIORITY_NOW and arg in self.device_entries:
            self.priority_now[arg] = True
            self.hass.async_create_task(self.async_settings_changed(reprice=False))

    def _step_pending_text(self) -> str:
        pe = self.price_engine
        return (f"The average of the three highest daily peaks is {pe.monthly_max_kw:.2f} kWh/h, which is in the "
                f"{pe.pending_tariff_kw:g} kW step. Power Controller still keeps the house inside the "
                f"{pe.active_tariff_kw:g} kW step. If the grid operator's app confirms the peaks, accept the new "
                "step for the rest of the month; if a measurement is wrong, keep the current step.")

    async def async_capacity_step(self, action: str) -> bool:
        """``accept``: use the pending higher step for the rest of the month. ``keep``: stay in the
        step in use and silence the reminder until tomorrow."""
        now = dt_util.now()
        if action == "accept":
            if not self.price_engine.accept_pending_step():
                return False
            _LOGGER.info("Capacity step %.0f kW accepted for %s", self.price_engine.active_tariff_kw, f"{now:%Y-%m}")
            await self._safe_call("persistent_notification", "dismiss", {"notification_id": "power_controller_tariff_stepup"})
            await self.async_settings_changed()
            return True
        if action == "keep":
            self.notifier.snooze_today(f"step_pending:{now:%Y-%m}", now)
            self.schedule_save()
            return True
        raise ValueError(f"Unknown action {action!r} (accept or keep)")

    async def async_test_notification(self) -> None:
        msg = {"key": "test", "level": "warning", "title": "Power Controller: test",
               "message": "Notifications from Power Controller reach this device.",
               "actions": [{"action": f"{ACTION_IGNORE}|test", "title": "Ignore today"}], "ts": dt_util.now().isoformat(),
               "category": "info", "icon": "mdi:bell-check-outline", "color": "#039be5"}
        calls = self.notifier.service_calls(msg, everyone=True)
        if not calls:
            raise ValueError("No receivers – add one under Settings → Notifications")
        for call in calls:
            await self._safe_call(*call)

    def notify_services_available(self) -> list[str]:
        try:
            names = self.hass.services.async_services().get("notify") or {}
        except AttributeError:          # no service registry (tests)
            names = {}
        return sorted(f"notify.{n}" for n in names if n not in ("send_message", "persistent_notification"))

    def notifications_payload(self) -> dict[str, Any]:
        return {"receivers": [dict(r) for r in self.notifier.receivers()],
                "available": self.notify_services_available(),
                "log": self.notifier.log[-10:], "active": sorted(self.notifier.active),
                "open": self.notifier.open_list()}

    async def async_notify_action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        """Receivers from the panel (2.15.0): add / remove / errors_only. 2.27.0: ack / unack a message."""
        if action in ("ack", "unack"):
            key = str(data.get("key") or "")
            if action == "unack":
                self.notifier.unacknowledge(key)
            elif not self.notifier.acknowledge(key, dt_util.now()):
                raise ValueError("This fault is already over")
            self.schedule_save()
            return self.notifications_payload()
        svc = str(data.get("service") or "").strip()
        if svc and "." not in svc:
            svc = f"notify.{svc}"
        recs = [dict(r) for r in self.notify_receivers]
        if action == "add":
            if not svc.startswith("notify.") or not self.hass.services.has_service("notify", svc.split(".", 1)[1]):
                raise ValueError(f"{svc or 'The service'} is not a notify service in Home Assistant")
            if not any(r["service"] == svc for r in recs):
                recs.append({"service": svc, "errors_only": bool(data.get("errors_only"))})
        elif action == "remove":
            recs = [r for r in recs if r["service"] != svc]
        elif action == "errors_only":
            for r in recs:
                if r["service"] == svc:
                    r["errors_only"] = bool(data.get("value"))
        else:
            raise ValueError(f"Unknown action {action!r}")
        self.notify_receivers = recs
        self._notify_migrated = True
        self.notifier.settings.receivers = [dict(r) for r in recs]
        self.notifier.settings.service = None
        self.schedule_save()
        return self.notifications_payload()

    async def _async_process_hourly_rollover(self, now: datetime, closed: ClosedHour) -> None:
        """Book the hour that just ended (called from the fast loop in the step that saw the
        new hour, with the energy of the ended hour – before anything is reset)."""
        self.warning_active = False
        prev_hour = closed.hour_start
        self._record_outdoor_hour(prev_hour)
        price_prev = self._hour_price(prev_hour, self.price_engine.monthly_energy_kwh)
        if prev_hour.month != now.month:
            self.price_engine.reset_monthly_counters()
            self._prune_hour_checks(now)
            stepped_up = False
        else:
            uncertain = self._own_hour_uncertain(closed, now)
            if uncertain:
                self.own_uncertain.add(hour_key(prev_hour))
            # only full hours measured by Power Controller are trusted (not the start-up estimate)
            if closed.full:
                self.own_hours[prev_hour.isoformat()] = round(closed.kwh, 4)
                self.own_hours = {k: v for k, v in self.own_hours.items() if k[:7] == prev_hour.isoformat()[:7]}
            plausible = closed.kwh <= max_hour_kwh_for_fuse(self.limiters.internal_limit_a)
            chk = check_hour(prev_hour, closed.kwh, uncertain, self._hour_check_limit(), self.hour_decisions)
            if plausible and chk is not None:
                self.hour_checks = [x for x in self.hour_checks if x["hour"] != chk["hour"]] + [chk]
                plausible = chk["decision"] == "confirmed"
            stepped_up = self.price_engine.record_hourly_consumption(prev_hour, closed.kwh, price_prev,
                                                                     count_peak=plausible)
        if now.strftime("%Y-%m-%d") != self._day_key:
            self._day_key = now.strftime("%Y-%m-%d")
            self._day_energy_kwh.clear()
            self._day_runtime_h.clear()

        # A new tariff version took effect (e.g. 1 January): reload so the per-period
        # price entities and capacity-step options follow the new price list.
        active = self.price_engine.tariff_version(now.date()).id
        if self._tariff_version_id is not None and active != self._tariff_version_id:
            await self._async_persist_state()
            self.hass.async_create_task(self.hass.config_entries.async_reload(self.hub_entry.entry_id))
            return
        self._tariff_version_id = active

        if stepped_up:
            await self._safe_call("persistent_notification", "create", {
                "title": "Power Controller: higher capacity step – approval needed",
                "message": self._step_pending_text() + " Accept it on the Power Controller panel (Overview) "
                           "or with the action power_controller.capacity_step.",
                "notification_id": "power_controller_tariff_stepup",
            })
        await self.async_run_price_update()
        if stepped_up:
            await self.async_run_planner()
        await self._async_persist_state()

    def _read_spot_prices(self, now: datetime) -> list[float]:
        np_entity = self._hub_cfg().get(CONF_NORDPOOL_SENSOR)
        st = self.hass.states.get(np_entity) if np_entity else None
        if st is None:
            return []

        def _vals(items: list[Any]) -> list[float]:
            out: list[float] = []
            for it in items or []:
                if isinstance(it, dict) and it.get("value") is not None:
                    out.append(float(it["value"]))
                elif isinstance(it, (int, float)):
                    out.append(float(it))
            return out

        today = _vals(st.attributes.get("raw_today") or st.attributes.get("today"))
        tomorrow = _vals(st.attributes.get("raw_tomorrow") or st.attributes.get("tomorrow"))
        scale = 0.01 if ("øre" in str(st.attributes.get("unit_of_measurement", "")).lower()
                         or "ore" in str(st.attributes.get("unit_of_measurement", "")).lower()
                         or (today and max(today) > 30)) else 1.0

        def _quarters(day: list[float]) -> list[float | None]:
            if len(day) >= 90:              # 15-minute prices (92/96/100 on DST days)
                return [v * scale for v in day[:96]] + [None] * max(0, 96 - len(day))
            return [None] * 96              # hourly only -> the planner uses the hourly price
        q = _quarters(today) + (_quarters(tomorrow) if tomorrow else [])
        self._spot_quarters = q[now.hour * 4:]
        if len(today) >= 90:
            today = self.price_engine.average_quarter_hourly_prices(today)
        if len(tomorrow) >= 90:
            tomorrow = self.price_engine.average_quarter_hourly_prices(tomorrow)
        unit = str(st.attributes.get("unit_of_measurement", "")).lower()
        if "øre" in unit or "ore" in unit or (today and max(today) > 30):
            today = [v / 100.0 for v in today]
            tomorrow = [v / 100.0 for v in tomorrow]
        if len(today) >= 24:
            self.price_engine.update_spot_history(now.date(), today[:24])
        if len(tomorrow) >= 24:
            self.price_engine.update_spot_history((now + timedelta(days=1)).date(), tomorrow[:24])
        return today[now.hour:] + tomorrow

    async def async_run_price_update(self) -> None:
        now = dt_util.now().replace(minute=0, second=0, microsecond=0)
        self.baseload_72h, self.price_series, self._spot_quarters = await self._async_price_inputs(now)
        self.async_set_updated_data(self._build_state_snapshot())

    async def _async_price_inputs(self, now: datetime) -> tuple[list[float], PriceSeries72h, list]:
        """Baseload, price series and 15-minute spot prices from the hour ``now`` on (2.24.1: also
        for the hour after the current one – the hh:59 plan starts there)."""
        known = self._read_spot_prices(now)
        spot_quarters = self._spot_quarters
        workday_mask = self._workday_mask(now)
        self._update_occupancy(now)
        baseload = self.price_engine.build_baseload_series_72h(
            now, workday_mask, away_mask_72h=self.planner._away_mask(
                now, PLANNING_HORIZON_HOURS, self.mode, self.arrival_time, self.departure_time,
                stays=self.plan_stays(),
            ),
            occupied_mask_72h=OccupancyProfile.occupied_mask(self.occ_hour_states),
        )
        # expected house load per hour from now: the plan's total (it already holds the baseload),
        # aligned with the plan's start; the baseload alone beyond the plan (2.23.0: was counted twice)
        off = int((now - self.plan_start).total_seconds() // 3600) if self.plan_start else None
        expected = [
            self.total_plan_72h[t + off] if off is not None and 0 <= t + off < len(self.total_plan_72h)
            else baseload[t]
            for t in range(PLANNING_HORIZON_HOURS)
        ]
        # 2.19.0: inputs for the spot forecast (outdoor forecast, optional external forecast entity)
        try:
            self.price_engine.outdoor_forecast_72h = await self._async_outdoor_forecast(now)
        except Exception:  # noqa: BLE001
            self.price_engine.outdoor_forecast_72h = None
        fc_ent = self._hub_cfg().get(CONF_SPOT_FORECAST_ENTITY)
        fc_st = self.hass.states.get(fc_ent) if fc_ent else None
        self.price_engine.external_forecast = external_prices(dict(fc_st.attributes)) if fc_st else {}
        series = self.price_engine.build_72h_price_series(
            start_time=now,
            spot_prices_72h=known,
            workday_mask_72h=workday_mask,
            monthly_kwh_used=self.price_engine.monthly_energy_kwh + self.energy_this_hour_kwh,
            expected_load_kwh_72h=expected,
            spot_quarters=spot_quarters,
        )
        return baseload, series, spot_quarters

    # ------------------------------------------------------------------
    # Loop 2: planner
    # ------------------------------------------------------------------
    @callback
    def _handle_scheduled_planning(self, _now: datetime) -> None:
        self.hass.async_create_task(self._async_reprice_and_replan())

    async def async_run_planner(self) -> None:
        if self._planner_running:
            return
        self._planner_running = True
        try:
            await self._async_run_planner_inner()
            self._plan_failed = False
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Planner run failed; keeping previous plan")
            self._plan_failed = True
        finally:
            self._planner_running = False

    async def _async_run_planner_inner(self) -> None:
        if self.price_series is None:
            await self.async_run_price_update()
        assert self.price_series is not None
        real_now = dt_util.now()
        now = real_now.replace(minute=0, second=0, microsecond=0)
        elapsed_min = (real_now - now).total_seconds() / 60.0
        if elapsed_min >= PLAN_NEXT_HOUR_MIN:
            # 2.23.3: the scheduled run at hh:59 plans the hour that is about to start. Planned from
            # the ending hour, a small EV need went into its last minute: start at hh:59, pause at hh:00.
            now, elapsed_min = now + timedelta(hours=1), 0.0
        if self.price_series.timestamps and self.price_series.timestamps[0] != now:
            # 2.24.1: inputs that start with the planned hour. The series of the ending hour put
            # every price and baseload one hour late (the night price on the first day hour).
            # The live series stays with the current hour until the hour is booked.
            spot_keep = self._spot_quarters
            self._plan_base, self._plan_series, self._plan_sq = await self._async_price_inputs(now)
            self._spot_quarters = spot_keep
        else:
            self._plan_base, self._plan_series, self._plan_sq = self.baseload_72h, self.price_series, self._spot_quarters
        if self.occ_start != now:
            self._update_occupancy(now)
        outdoor = await self._async_outdoor_forecast(now)
        self._plan_outdoor = list(outdoor)
        sched_ids = {
            self.device_cfg(eid).get(CONF_SCHEDULE_ENTITY)
            for eid in self.device_entries
            if self.device_cfg(eid).get(CONF_SCHEDULE_ENTITY)
        }
        masks = self._sched_masks = await self._async_schedule_masks(sched_ids, now)

        self.sync_cop_tables()                      # before the room models are read
        specs = [self._device_spec(eid, masks) for eid in self.device_entries]
        caps = self.price_engine.hourly_cap_series_72h(now)
        prices = self._plan_series.total_price_15m or self._plan_series.total_price_72h
        result_plans = await self.hass.async_add_executor_job(
            lambda: self.planner.optimize_72h(
                now, self.mode, prices, outdoor, self._plan_base,
                self.price_engine.active_tariff_kw,
                min(self.limiters.effective_phase_limits_a().values()),
                specs, self.arrival_time, self.departure_time, caps, self.priority_profile,
                ev_delay_penalty=self.control.ev_delay_penalty_nok,
                elapsed_min=elapsed_min,
                ev_pause_penalty=self.control.ev_pause_penalty_nok,
                ev_min_block_h=self.control.ev_min_block_h,
                stays=self.plan_stays(),
            )
        )
        self._apply_plan_result(self.planner.last_result, result_plans)
        self.plan_start = now
        self.last_plan_ts = dt_util.now()
        self.plan_baseload_72h = list(self._plan_base)
        try:
            self._log_plan(real_now, caps, prices, outdoor)
        except Exception:  # noqa: BLE001 – the log must never disturb the plan
            _LOGGER.debug("Decision log: plan snapshot failed", exc_info=True)
        self.total_plan_72h = [
            round(self._plan_base[t] + sum(float(p[t]) for p in self.plans_72h.values() if t < len(p) and p[t] is not None), 3)
            for t in range(PLANNING_HORIZON_HOURS)
        ]
        _LOGGER.debug("Plan solved by %s in %.0f ms", self.plan_result.solver, self.plan_result.solve_ms)
        await self._async_run_shadow_planner(now, outdoor, specs)
        await self._async_run_reference_planner(now, outdoor, specs)
        if self._step_advice_force or (now.hour >= STEP_ADVICE_HOUR and self._step_advice_day != now.date().isoformat()):
            try:
                await self._async_step_advice(now, outdoor, specs, prices, result_plans)
            except Exception:  # noqa: BLE001 – advice must never disturb the real plan
                _LOGGER.exception("Step advice failed")
            self._step_advice_force = False
        self.async_set_updated_data(self._build_state_snapshot())

    async def _async_step_advice(self, now: datetime, outdoor: list[float], specs: list[dict],
                                 prices: list[float], plans_now: dict[str, list]) -> None:
        """Plan again with the next capacity step and compare (step_advice.py)."""
        import calendar
        pe = self.price_engine
        self._step_advice_day = now.date().isoformat()
        if pe.pending_tariff_kw > 0:            # the month's peaks already point higher: approval flow
            self.step_advice = {"verdict": "pending", "current_kw": pe.active_tariff_kw,
                                "next_kw": pe.pending_tariff_kw, "ts": now.isoformat()}
            return
        nxt = pe.next_step_kw(now.date())
        spp = self.planner.last_result.slots_per_hour or 1
        dt = 1.0 / spp
        days_left = calendar.monthrange(now.year, now.month)[1] - (now.day - 1) - now.hour / 24.0
        if nxt is None:
            self.step_advice = {"verdict": "no_next_step", "current_kw": pe.active_tariff_kw, "ts": now.isoformat()}
            return
        caps_hi = pe.hourly_cap_series_72h(now, step_kw=nxt)
        plans_hi = await self.hass.async_add_executor_job(
            lambda: self.advice_planner.optimize_72h(
                now, self.mode, prices, outdoor, self._plan_base, nxt,
                min(self.limiters.effective_phase_limits_a().values()),
                specs, self.arrival_time, self.departure_time, caps_hi, self.priority_profile,
                ev_delay_penalty=self.control.ev_delay_penalty_nok,
                stays=self.plan_stays(),
            )
        )
        known = [p for p in prices if p is not None]
        self.step_advice = {**evaluate_step(
            pe.active_tariff_kw, nxt, pe.step_fee_nok(pe.active_tariff_kw, now.date()), pe.step_fee_nok(nxt, now.date()),
            plan_cost(plans_now, prices, dt), plan_cost(plans_hi, prices, dt),
            dict(self.plan_slots.unmet), dict(self.advice_planner.last_result.unmet),
            sum(known) / len(known) if known else 1.0, len(prices) * dt, days_left, self._step_advice_history,
        ), "ts": now.isoformat()}
        _LOGGER.info("Step advice: %s", self.step_advice)
        self.schedule_save()

    async def async_step_advice_action(self, action: str, step_kw: float | None = None) -> dict[str, Any] | None:
        """From the panel / notification: ``check`` now, or ``accept`` the advised step."""
        if action == "check":
            self._step_advice_force = True
            await self.async_run_planner()
        elif action == "accept":
            kw = float(step_kw or (self.step_advice or {}).get("next_kw") or 0)
            if not self.price_engine.accept_step(kw):
                raise ValueError("That step is not higher than the one in use")
            _LOGGER.info("Capacity step %.0f kW accepted from the step advice", kw)
            if self.step_advice:
                self.step_advice["accepted_kw"] = kw
            await self.async_settings_changed()
        else:
            raise ValueError(f"Unknown action {action!r}")
        return self.step_advice

    def _apply_plan_result(self, raw: PlanResult, plans: dict[str, list[float | None]]) -> None:
        """Keep the 15-minute plan for real-time control and an hourly view for the UI/history."""
        spp = raw.slots_per_hour or 1
        self.plan_spp = spp
        self.plan_slots = raw
        self.plans_15m = plans
        self.pipe_quarters = dict(raw.pipe_quarters)
        view = PlanResult(
            plans={k: aggregate_hourly(v, spp) for k, v in plans.items()},
            setpoints={k: aggregate_hourly(v, spp, "max") for k, v in raw.setpoints.items()},
            predicted_temps={k: aggregate_hourly(v, spp, "last") for k, v in raw.predicted_temps.items()},
            targets={k: aggregate_hourly(v, spp, "max") for k, v in raw.targets.items()},
            legionella_hours=dict(raw.legionella_hours),
            legionella_slots=dict(raw.legionella_slots),
            solver=raw.solver, solve_ms=raw.solve_ms, unmet=dict(raw.unmet),
            forecast_only=list(raw.forecast_only),
            uncontrolled_72h=aggregate_hourly(raw.uncontrolled_72h, spp) or [],
            slots_per_hour=1, ev_min_unmet=dict(raw.ev_min_unmet),
            warmup_start={k: v // spp for k, v in raw.warmup_start.items()},
            comfort_starts={k: [(t // spp, x) for t, x in v] for k, v in raw.comfort_starts.items()},
        )
        self.plan_result = view
        self.plans_72h = view.plans

    def slot_idx(self, now: datetime | None = None) -> int:
        """Index of the current slot in the 15-minute plan."""
        now = now or dt_util.now()
        if self.plan_start is None:
            return 0
        return max(0, int((now - self.plan_start).total_seconds() // (3600 / max(1, self.plan_spp))))

    def ev_charge_plan(self, eid: str) -> list[float]:
        """The device's 15-minute plan without cabin preheating (2.28.0)."""
        plan = [float(x or 0.0) for x in self.plans_15m.get(eid) or []]
        pre = self.plan_slots.ev_preheat.get(eid) if self.plan_slots else None
        return [max(0.0, round(a - b, 3)) for a, b in zip(plan, pre)] if pre else plan

    def planned_finish(self, eid: str, now: datetime | None = None) -> tuple[datetime | None, float]:
        """(end of the last planned slot with energy, planned kWh from now) – e.g. when the EV
        is done charging *according to the plan*, not extrapolated from the power right now."""
        now = now or dt_util.now()
        plan = self.ev_charge_plan(eid)
        if self.plan_start is None or not plan:
            return None, 0.0
        slot_s = 3600 / max(1, self.plan_spp)
        i0 = self.slot_idx(now)
        last = None
        kwh = 0.0
        for i in range(i0, len(plan)):
            kw = float(plan[i] or 0.0)
            if kw > 0.05:
                last = i
                kwh += kw * slot_s / 3600
        if last is None:
            return None, 0.0
        return self.plan_start + timedelta(seconds=(last + 1) * slot_s), round(kwh, 2)

    def planned_next_start(self, eid: str, now: datetime | None = None) -> datetime | None:
        """Start of the next planned slot with energy (now or later)."""
        now = now or dt_util.now()
        plan = self.ev_charge_plan(eid)
        if self.plan_start is None:
            return None
        slot_s = 3600 / max(1, self.plan_spp)
        for i in range(self.slot_idx(now), len(plan)):
            if float(plan[i] or 0.0) > 0.05:
                return max(now, self.plan_start + timedelta(seconds=i * slot_s))
        return None

    def status_lines(self, now: datetime | None = None) -> list[dict]:
        """Household status text (2.14.0) – see status_text.build_status."""
        now = now or dt_util.now()
        facts: dict[str, Any] = {"safe_mode": self.safe_mode_active and not self.startup_wait,
                                 "limiting": bool(self.warning_active) and (
                                     "hour" if self.energy_projected_kwh > self.hour_allowance_kwh else "fuse"),
                                 "step_pending_kw": self.price_engine.pending_tariff_kw or None,
                                 "mode": self.mode.value, "arrival": self.arrival_time,
                                 "evs": [], "appliances": [], "simple": [], "hotwater": [],
                                 "problems": [{"name": (self.device_entries[k].title if k in self.device_entries
                                                        else self.zone_name(k)), "kind": v}
                                              for k, v in self._target_problems.items()]}
        for eid, entry in self.device_entries.items():
            d = self.device_cfg(eid)
            dtype = d.get(CONF_DEVICE_TYPE)
            name = (d.get(CONF_STATUS_NAME) or "").strip() or nn_name(entry.title)   # 2.17.2: Nynorsk
            try:
                if dtype == DeviceType.EV_CHARGER:
                    plugged = self.ev_plugged_in(d)
                    if not plugged or self.ev_home(d) is False:     # 2.28.0: another car
                        continue
                    fin, _ = self.planned_finish(eid, now)
                    facts["evs"].append({"name": name, "plugged": True, "charging": self.ev_is_charging(eid, d),
                                         "kw": self.get_device_live_power_kw(eid), "finish": fin,
                                         "next_start": self.planned_next_start(eid, now),
                                         "target_reached": float(self.plan_result.unmet.get(eid) or 0.0) <= 0.5})
                elif dtype == DeviceType.APPLIANCE:
                    s_ = self.appliance_status(eid, now)
                    facts["appliances"].append({"name": name, "state_class": s_["state_class"],
                                                "program": s_["program_name"], "start_at": s_["start_at"],
                                                "finish_at": s_["finish_at"], "paused": s_.get("paused"),
                                                "held": bool(self.appliance_held(eid))})
                elif dtype == DeviceType.SIMPLE_APPLIANCE:
                    st = self.simple_status(eid, now)
                    facts["simple"].append({"name": name, "running": st["running"],
                                            "remaining_min": round(st["remaining_h"] * 60) if st["running"] else None})
                elif dtype == DeviceType.CLIMATE_HOTWATER:
                    facts["hotwater"].append({"name": name, "safe_mode": self.hotwater_safe_mode(eid, now),
                                              # 2.30.0: normal while away, so only the card says it then
                                              "legionella_due": self.mode != GridMode.AWAY
                                              and self.legionella_status(eid, now)["legionella_warn"]})
            except Exception:  # noqa: BLE001 – the status text must never break the loop
                _LOGGER.debug("Status text: %s skipped", eid, exc_info=True)
        return build_status(facts, now)

    def _ev_finish_attrs(self, eid: str, now: datetime) -> dict[str, Any]:
        fin, kwh = self.planned_finish(eid, now) if self.ev_plugged_in(self.device_cfg(eid)) else (None, 0.0)
        return {"planned_finish": fin.isoformat() if fin else None, "planned_kwh": kwh,
                "planned_target_reached": fin is not None and float(self.plan_result.unmet.get(eid) or 0.0) <= 0.5}

    def _device_spec(self, eid: str, masks: dict[str, list[bool]]) -> dict[str, Any]:
        d = self.device_cfg(eid)
        dtype = DeviceType(d[CONF_DEVICE_TYPE])
        sched = d.get(CONF_SCHEDULE_ENTITY)
        own = self.schedules.for_device(eid) if dtype in SCHEDULE_TYPES else None
        has_schedule = own is not None or bool(sched and sched in masks)
        if own is not None:
            mask = own.mask(self.occ_start or dt_util.now(), PLANNING_HORIZON_HOURS)   # own schedule wins
        elif sched and sched in masks:
            mask = masks[sched]                      # then a Home Assistant schedule helper
        elif dtype in (DeviceType.CLIMATE_HEATING, DeviceType.CLIMATE_HOTWATER) and self.occ_hour_states:
            during = d.get(CONF_COMFORT_DURING) if dtype == DeviceType.CLIMATE_HEATING else None
            if dtype == DeviceType.CLIMATE_HOTWATER:
                # hot water at nominal temperature while people are home and awake
                mask = OccupancyProfile.occupied_mask(self.occ_hour_states)
            else:
                states = self.occ_hour_states
                if self.room_type(eid) == ROOM_BEDROOM and self.mode != GridMode.AWAY:
                    states = apply_room_state(states, self.bedroom_state(eid))
                mask = room_comfort_mask(states, during, self.room_type(eid))
        else:
            mask = [True] * PLANNING_HORIZON_HOURS
        # 2.26.0: the plan made at 23:59 starts with the next day – nothing is done of that day's need yet
        new_day = bool(self.occ_start and self.occ_start.date() > dt_util.now().date())
        spec: dict[str, Any] = {
            "entry_id": eid,
            "device_type": dtype,
            "phase_pair": self.device_phase_pair(d),
            "nominal_power_kw": self.device_nominal_kw(d),
            "plan_priority": self.plan_priority.get(eid, 5),
            "committed": self.committed.get(eid, False),
            "priority_now": self.priority_now.get(eid, False),
        }
        if dtype == DeviceType.CLIMATE_HEATING:
            zid = d.get(CONF_ZONE_ID) or "default_zone"
            zone = self.zones.get(zid) or next(iter(self.zones.values()))
            off = self.temp_offset.get(eid, 0.0)                 # the household's ± correction (2.15.0)
            comfort = (self._read_float(d.get(CONF_COMFORT_TEMP_ENTITY)) or 22.0) + off
            eco = (self._read_float(d.get(CONF_ECO_TEMP_ENTITY)) or 18.0) + off
            sleep_72h = None
            if self.room_type(eid) == ROOM_BEDROOM and self.occ_hour_states and self.mode != GridMode.AWAY:
                if has_schedule:
                    # 2.15.0: the room's own schedule decides when it wakes up – the house's sleeping
                    # hours count only outside its comfort blocks; the room's Sleeping / Awake
                    # selector still decides the next hours
                    house_sleep = [STATE_SLEEP in st for st in self.occ_hour_states]
                    sleep_72h = [hs and not (i < len(mask) and mask[i]) for i, hs in enumerate(house_sleep)]
                    rs = self.bedroom_state(eid)
                    if rs in (ROOM_SLEEPING, ROOM_AWAKE):
                        for i in range(min(OVERRIDE_HOURS, len(sleep_72h))):
                            sleep_72h[i] = rs == ROOM_SLEEPING
                else:
                    states = apply_room_state(self.occ_hour_states, self.bedroom_state(eid))
                    sleep_72h = [STATE_SLEEP in st for st in states]
                # while the bedroom sleeps it is never heated above eco – not even for a comfort period
                # that an own / HA schedule starts at the same time (owner: heat only once awake)
                mask = [m and not (i < len(sleep_72h) and sleep_72h[i]) for i, m in enumerate(mask)]
            came = self.arrived_at if self.mode == GridMode.HOME else self.arrival_time
            if self.room_type(eid) != ROOM_BEDROOM and came is not None:
                # 2.29.0: just arrived while the schedule says sleeping (or away): comfort for the first hours.
                # 2.30.3: also in the plans made before the arrival – the one a minute before lowered the rooms
                base, until = self.occ_start or dt_util.now(), came + timedelta(hours=NIGHT_COMFORT_H)
                mask = [m or came - timedelta(hours=1) < base + timedelta(hours=i) < until for i, m in enumerate(mask)]
            self._comfort_series[eid] = (self.occ_start or dt_util.now(), list(mask))
            spec.update(
                room_type=self.room_type(eid),
                sleep_72h=sleep_72h,
                comfort_lead_min=max(comfort_lead_minutes(zone.status) if self.room_type(eid) == ROOM_LIVING else 0,
                                     self.warmup_margin.get(zid, 0)),
                # 2.21.1: an unreliable model (stuck at a bound) plans with its start values
                zone_id=zid, alpha=zone.plan_params[0], beta=zone.plan_params[1],
                heating_coefficient=float(d.get(CONF_HEATING_COEFFICIENT, 1.0)),
                cop_curve=CopCurve.from_config(d), cop_now=self.cop_now(eid), heat_per_kw_now=self.heat_per_kw_now(eid),
                # 2.30.1: one room, one temperature – the same for all its heaters and for the learning
                current_temp=next((t for t in (self.zone_room_temp(zid), self._read_float(d.get(CONF_ROOM_TEMP_SENSOR)))
                                   if t is not None), 20.0),
                oot_temp=self._read_float(d.get(CONF_OOT_TEMP_ENTITY)) or 10.0,
                target_temps_72h=[comfort if m else eco for m in mask],
                eco_temp=eco,
                comfort_temp=comfort,
                # 2.29.0: extra heating time before an arrival
                arrival_curve=LeadCurve(self.control.arrival_warm_c, self.control.arrival_warm_h,
                                        self.control.arrival_cold_c, self.control.arrival_cold_h),
                away_elapsed_h=((dt_util.now() - self.away_since).total_seconds() / 3600.0
                                if self.away_since is not None and self.mode != GridMode.HOME else None),
                comfort_tolerance_c=max(0.0, float(self.control.comfort_tolerance_c)),
                heater_kind=d.get(CONF_HEATER_KIND, HEATER_ON_OFF),
                # 2.22.0: a floor sensor zone loses heat to the room air
                floor=self.zone_is_floor(zid),
                ref_temp_c=self.zone_ref_temp(zid, 0.0) if self.zone_is_floor(zid) else None,
                # 2.30.1: a floor thermostat in a room that other heaters heat too
                floor_in_room=self.floor_in_room(eid),
                floor_temp=self.floor_temp_c(eid) if self.floor_in_room(eid) else None,
                floor_loss=self.floor_models.get(eid, FloorModel()).params(self.device_nominal_kw(d)),
                # used when NOT committed: the device's own setpoint decides its consumption
                hold_setpoint=self._climate_setpoint(d.get(CONF_TARGET_ENTITY)),
            )
        elif dtype == DeviceType.CLIMATE_HOTWATER:
            nom_t = self._read_float(d.get(CONF_NOMINAL_TEMP_ENTITY)) or 65.0
            min_t = self._read_float(d.get(CONF_MIN_TEMP_ENTITY)) or 50.0
            spec.update(
                # None -> quota model; a reading older than 2 h is not the tank's temperature any more
                current_temp=self.water_temp_c(d, HOTWATER_SAFE_MODE_S),
                # 2.21.0: the minimum is the floor in every hour – the tank's heat between minimum and
                # nominal is used as storage (was: nominal in every comfort hour)
                min_temps_72h=[min_t] * len(mask),
                nominal_temp=nom_t, min_temp=min_t,
                oot_temp=self._read_float(d.get(CONF_OOT_TEMP_ENTITY)) or 15.0,
                tank_volume_l=float(d.get(CONF_TANK_VOLUME_L, 200.0)),
                daily_quota_hours=float(d.get(CONF_DAILY_QUOTA_HOURS, 3.0)),
                energy_done_today_kwh=0.0 if new_day else self._day_energy_kwh.get(eid, 0.0),
                last_legionella_ts=self.legionella_from(eid),
                legionella_temp=self.legionella_cfg(d)[0], legionella_hold_min=self.legionella_cfg(d)[1],
            )
            tank = self.tanks.get(eid)
            if tank is not None and (tank.samples > 0 or tank.manual):
                spec.update(tank_loss_fraction=tank.loss_fraction_per_h,
                            draw_kw_72h=tank.draw_kw_series(self.occ_start or dt_util.now(), PLANNING_HORIZON_HOURS, self.is_workday))
        elif dtype == DeviceType.EV_CHARGER:
            avail = self._state_on(d.get(CONF_EV_AVAILABILITY_SWITCH))
            connected = self.ev_plugged_in(d) and avail is not False and self.ev_home(d) is not False
            soc = self._read_float(d.get(CONF_EV_SOC_SENSOR))
            cap_kwh = float((d.get(CONF_EV_BATTERY_KWH) or 75.0))
            need = self.ev_energy_needed_kwh(eid, d)
            min_soc = self.ev_min_soc.get(eid, 30.0)
            min_need = max(0.0, (min_soc - (soc if soc is not None else 50.0)) / 100.0 * cap_kwh)
            min_dl = ev_min_soc_deadline(self.ev_session_start.get(eid), self.ev_min_since.get(eid)) \
                if self.ev_min_soc_enabled.get(eid, True) and connected else None
            spec.update(
                connected=connected, energy_needed_kwh=need,
                live_power_kw=self.get_device_live_power_kw(eid),
                # a session only counts as charging when power actually flows
                charging=connected and self.ev_is_charging(eid, d),
                min_power_kw=float((d.get(CONF_EV_MIN_CURRENT_A) or 6)) * 230.0 / 1000.0,
                # "no deadline": charge as cheaply as possible within the horizon, sooner is better
                # 2.26.0: at a cabin the car leaves with the guests -> ready by the departure
                finish_by=self.finish_by.get(eid) if self.ev_deadline_enabled.get(eid, True) else self.ev_leaves_at(),
                min_energy_kwh=min_need if min_dl else 0.0,
                min_deadline=min_dl,
                # 2.24.0: charging losses and the optimal current range
                loss_warm=max(0.0, float(self.control.ev_loss_warm_pct)) / 100.0,
                loss_cold=max(0.0, float(self.control.ev_loss_cold_pct)) / 100.0,
                plugged_h=self.ev_battery_cool_h(eid),
                opt_min_kw=self.ev_opt_range_kw(d)[0],
                opt_max_kw=self.ev_opt_range_kw(d)[1],
                **self._ev_car_spec(eid, d),
            )
        elif dtype == DeviceType.APPLIANCE:
            spec["committed"] = False
            spec["fixed_load_15m"] = self.appliance_expected_15m(eid)
        elif dtype == DeviceType.SIMPLE_APPLIANCE:
            st = self.simple_status(eid)
            spec.update(committed=False, daily_kwh=st["daily_kwh"], running_rest_kwh=st["rest_kwh"],
                        occupied_mask_72h=OccupancyProfile.occupied_mask(self.occ_hour_states))
        elif dtype == DeviceType.SWITCH:
            spec.update(
                runtime_hours=self.runtime_hours.get(eid, 2.0),
                runtime_done_today_h=0.0 if new_day else self._day_runtime_h.get(eid, 0.0),
                schedule_mask_72h=mask,
            )
        elif dtype == DeviceType.PIPE_HEATING:
            pc = self.pipe_cfg(d)
            frac, _t = self.pipe_fractions(d)
            spec.update(pipe_fraction_72h=[round(f, 4) for f in frac], pipe_mode=self.pipe_mode(d),
                        pipe_max_switch_hour=pc["max_hour"], pipe_max_switch_day=pc["max_day"])
        return spec

    # ------------------------------------------------------------------
    # Shadow evaluation (Norgespris vs. spot) – never actuates
    # ------------------------------------------------------------------
    async def _async_run_shadow_planner(self, now: datetime, outdoor: list[float], specs: list[dict]) -> None:
        if not self.shadow.enabled or self.price_series is None:
            return
        try:
            eng = self.shadow.shadow_engine(self.price_engine)
            series = eng.build_72h_price_series(
                start_time=now,
                spot_prices_72h=self._plan_series.raw_spot_72h,
                workday_mask_72h=self._workday_mask(now),
                monthly_kwh_used=eng.monthly_energy_kwh,
                expected_load_kwh_72h=self.total_plan_72h,
                spot_quarters=self._plan_sq,
            )
            shadow_specs = self.shadow.shadow_specs(specs)
            plans = await self.hass.async_add_executor_job(
                lambda: self.shadow_planner.optimize_72h(
                    now, self.mode, series.total_price_15m or series.total_price_72h, outdoor, self._plan_base,
                    eng.active_tariff_kw, min(self.limiters.effective_phase_limits_a().values()),
                    shadow_specs, self.arrival_time, self.departure_time,
                    eng.hourly_cap_series_72h(now), self.priority_profile,
                    ev_delay_penalty=self.control.ev_delay_penalty_nok,
                    stays=self.plan_stays(),
                )
            )
            spp = self.shadow_planner.last_result.slots_per_hour or 1
            # the shadow ledgers book whole hours -> hourly kWh
            self.shadow_plans = {k: aggregate_hourly(v, spp) for k, v in plans.items()}
            self.shadow_plan_start = now
        except Exception:  # noqa: BLE001 – the shadow must never disturb the real controller
            _LOGGER.exception("Shadow planner failed")

    def _close_shadow_hour(self, hour_ts: datetime) -> None:
        """Book the finished hour, then take the shadow plan for the hour that starts now.
        The benchmark's reference run is booked the same way (2.20.0)."""
        try:
            self._book_shadow_hour(hour_ts)
        finally:
            self._take_shadow_hour_plan(hour_ts + timedelta(hours=1))
        try:
            self._book_reference_hour(hour_ts)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Benchmark bookkeeping failed")
        finally:
            self._take_reference_hour_plan(hour_ts + timedelta(hours=1))

    # ------------------------------------------------------------------ report & benchmark (2.20.0)
    def _record_consumption(self, hour_ts: datetime) -> None:
        try:
            hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
            price = self._hour_price(hour_ts, self.price_engine.monthly_energy_kwh)
            self.consumption.add_hour(hour_ts, self.energy_this_hour_kwh, price, dict(self._hour_dev_kwh))
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Consumption ledger failed")

    async def _async_backfill_consumption(self) -> None:
        """Once: daily totals for up to five years back from the grid meter's long-term statistics
        (Home Assistant keeps them without a time limit). Only days not in the ledger are added."""
        from .report import KEEP_DAYS
        if self._consumption_backfill_days >= KEEP_DAYS:
            return
        now = dt_util.now()
        start = (now - timedelta(days=KEEP_DAYS)).replace(hour=0, minute=0, second=0, microsecond=0)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        hours = await self._async_meter_hour_stats(start, today)
        if hours is None:
            return
        days: dict[Any, float] = {}
        for ts, kwh in hours:
            days[ts.date()] = days.get(ts.date(), 0.0) + kwh
        added = sum(1 for d, k in days.items() if self.consumption.backfill_day(d, k))
        self._consumption_backfill_days = KEEP_DAYS
        _LOGGER.info("Consumption report: %d earlier days filled from the meter's statistics", added)
        self.schedule_save()

    def _device_meta(self) -> dict[str, dict[str, Any]]:
        return {eid: {"name": e.title, "type": str(self.device_cfg(eid).get(CONF_DEVICE_TYPE))}
                for eid, e in self.device_entries.items()}

    def report_payload(self, period: str = "day") -> dict[str, Any]:
        return {"report": self.consumption.report(period, dt_util.now().date(), self._device_meta()),
                "benchmark": self.benchmark_payload()}

    async def _async_run_reference_planner(self, now: datetime, outdoor: list[float], specs: list[dict]) -> None:
        """The benchmark's reference: the same house and comfort, but the plan ignores prices and the
        capacity step (flat price, only the main fuse) – it uses the least energy and charges at once."""
        try:
            ref_specs = self.reference.shadow_specs(specs)
            H = PLANNING_HORIZON_HOURS
            plans = await self.hass.async_add_executor_job(
                lambda: self.reference_planner.optimize_72h(
                    now, self.mode, [1.0] * H, outdoor, self._plan_base, 999.0,
                    min(self.limiters.effective_phase_limits_a().values()),
                    ref_specs, self.arrival_time, self.departure_time, [999.0] * H, self.priority_profile,
                    ev_delay_penalty=self.control.ev_delay_penalty_nok,
                    stays=self.plan_stays(),
                )
            )
            spp = self.reference_planner.last_result.slots_per_hour or 1
            self.reference_plans = {k: aggregate_hourly(v, spp) for k, v in plans.items()}
            self.reference_plan_start = now
        except Exception:  # noqa: BLE001 – never disturb the real controller
            _LOGGER.exception("Reference planner failed")

    def _take_reference_hour_plan(self, hour_ts: datetime) -> None:
        hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
        self._ref_hour_ts, self._ref_hour_plan = hour_ts, None
        if self.reference_plan_start is None:
            return
        idx = int(round((hour_ts - self.reference_plan_start).total_seconds() / 3600.0))
        self._ref_hour_plan = {eid: plan[idx] if 0 <= idx < len(plan) else None
                               for eid, plan in self.reference_plans.items()}

    def _book_reference_hour(self, hour_ts: datetime) -> None:
        if self.price_series is None or not self.price_series.timestamps:
            return
        hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
        ps = self.price_series
        idx = int(round((hour_ts - ps.timestamps[0]).total_seconds() / 3600.0))
        if not 0 <= idx < len(ps.raw_spot_72h):
            return
        self.reference.shadow_model = self.price_engine.price_model.value   # same prices as reality
        ref_hour = dict(self._ref_hour_plan or {}) if self._ref_hour_ts == hour_ts else {}
        self.reference.close_hour(
            hour_ts=hour_ts, real_engine=self.price_engine, spot_nok=ps.raw_spot_72h[idx],
            spot_is_forecast=ps.spot_is_forecast_72h[idx], is_workday=self._workday_mask(hour_ts)[0],
            measured_kwh=self.energy_this_hour_kwh, actual_device_kwh=dict(self._hour_dev_kwh),
            shadow_device_kwh=ref_hour, specs=[self._device_spec(eid, self._sched_masks) for eid in self.device_entries],
        )

    def benchmark_payload(self) -> dict[str, Any]:
        """KPIs of this month: Power Controller (actual) vs. the reference that ignores prices."""
        r, pe = self.reference, self.price_engine
        out: dict[str, Any] = {"sources": BENCHMARK_SOURCES}
        if not r.month:
            return {**out, "waiting": True}
        m = r.month_summary(pe, same_capacity=False)
        act, ref = m["actual"], m["optimised_spot"]
        ref_energy = ref["energy_nok"] + ref["grid_energy_nok"] + ref["ev_settlement_nok"] + ref.get("pending_nok", 0.0)
        act_energy = act["energy_nok"] + act["grid_energy_nok"]
        energy_saving = ref_energy - act_energy
        shifted = r.shifted_kwh
        hist = {k: round(h["optimised_spot"]["total_nok"] - h["actual"]["total_nok"], 2) for k, h in sorted(r.history.items())}
        return {**out, "month": m["month"], "hours": m["hours"],
                "saving_nok": round(ref["total_nok"] - act["total_nok"], 2),
                "saving_pct": round(100.0 * (ref["total_nok"] - act["total_nok"]) / ref["total_nok"], 1) if ref["total_nok"] > 1 else None,
                "energy_saving_nok": round(energy_saving, 2),
                "capacity_saving_nok": round(ref["capacity_nok"] - act["capacity_nok"], 2),
                "actual_kwh": act["kwh"], "reference_kwh": round(ref["kwh"] + ref.get("pending_kwh", 0.0), 2),
                "extra_kwh": round(act["kwh"] - ref["kwh"] - ref.get("pending_kwh", 0.0), 2),
                "shifted_kwh": round(shifted, 1),
                "nok_per_shifted_kwh": round(energy_saving / shifted, 3) if shifted >= 1.0 else None,
                "peak_actual_kw": act["top3_mean_kw"], "peak_reference_kw": ref["top3_mean_kw"],
                "actual_nok": act["total_nok"], "reference_nok": ref["total_nok"], "history": hist}

    def _book_shadow_hour(self, hour_ts: datetime) -> None:
        """Book the finished hour in the shadow ledgers (actual / passive / optimised)."""
        if not self.shadow.enabled or self.price_series is None or not self.price_series.timestamps:
            return
        try:
            hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
            ps = self.price_series
            idx = int(round((hour_ts - ps.timestamps[0]).total_seconds() / 3600.0))
            if not 0 <= idx < len(ps.raw_spot_72h):
                return
            # the plan valid when this hour started (none after a restart: the hour is booked as actual)
            shadow_hour = dict(self._shadow_hour_plan or {}) if self._shadow_hour_ts == hour_ts else {}
            specs = [self._device_spec(eid, self._sched_masks) for eid in self.device_entries]
            self.shadow.close_hour(
                hour_ts=hour_ts,
                real_engine=self.price_engine,
                spot_nok=ps.raw_spot_72h[idx],
                spot_is_forecast=ps.spot_is_forecast_72h[idx],
                is_workday=self._workday_mask(hour_ts)[0],
                measured_kwh=self.energy_this_hour_kwh,
                actual_device_kwh=dict(self._hour_dev_kwh),
                shadow_device_kwh=shadow_hour,
                specs=specs,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Shadow bookkeeping failed")

    def _take_shadow_hour_plan(self, hour_ts: datetime) -> None:
        """Remember the shadow plan for the hour that starts now (2.17.2) – booked when it ends."""
        hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
        self._shadow_hour_ts, self._shadow_hour_plan = hour_ts, None
        if self.shadow_plan_start is None:
            return
        sidx = int(round((hour_ts - self.shadow_plan_start).total_seconds() / 3600.0))
        self._shadow_hour_plan = {eid: plan[sidx] if 0 <= sidx < len(plan) else None
                                  for eid, plan in self.shadow_plans.items()}

    def _record_plan_history(self, hour_ts: datetime) -> None:
        """Plan vs. actual for the finished hour (kept 7 days) – the plan that was valid for it."""
        try:
            hour_ts = hour_ts.replace(minute=0, second=0, microsecond=0)
            idx = plan_index(self.plan_start, hour_ts) if self.plan_start else None
            planned = {eid: value_at(p, idx) for eid, p in self.plans_72h.items()} if idx is not None else {}
            self.plan_history.append({
                "ts": hour_ts.isoformat(),
                "planned_kwh": round(sum(float(v or 0.0) for v in planned.values())
                                     + float(value_at(self.plan_baseload_72h, idx or 0) or 0.0), 3),
                "actual_kwh": round(self.energy_this_hour_kwh, 3),
                "devices": {eid: [round(float(planned.get(eid) or 0.0), 3), round(self._hour_dev_kwh.get(eid, 0.0), 3)]
                            for eid in self.device_entries},
                "price": round(float(self.price_series.total_price_72h[0]), 4) if self.price_series else None,
            })
            self.plan_history = self.plan_history[-168:]
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Plan history bookkeeping failed")

    async def async_set_shadow_model(self, model: str) -> None:
        self.shadow.shadow_model = model
        self.shadow.reset()
        self.shadow_plans = {}
        await self.async_settings_changed(reprice=False)

    async def async_reset_shadow(self) -> None:
        self.shadow.reset()
        self.shadow_plans = {}
        await self.async_settings_changed(reprice=False)

    # ------------------------------------------------------------------
    # Loop 3: fast distribution + all actuation
    # ------------------------------------------------------------------
    @callback
    def _handle_grid_sensor_event(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> dict[str, Any]:
        now = dt_util.now()
        dt_s = 10.0 if self._last_fast_ts is None else max(0.5, min(60.0, (now - self._last_fast_ts).total_seconds()))
        self._last_fast_ts = now
        cfg = self._hub_cfg()
        timeout = self._timeout()

        active_kw = self._read_float(cfg.get(CONF_ACTIVE_POWER_SENSOR), max_age_s=timeout)
        grid_valid = active_kw is not None
        self.grid_power_kw = active_kw or 0.0

        # Energy this hour: integrated grid power (like a kW→kWh utility meter reset every
        # hour) or the configured hourly energy sensor. The ended hour is closed in this same
        # step, with its own energy, before anything is reset.
        hs_id = cfg.get(CONF_HOUR_ENERGY_SENSOR)
        hs_state = self.hass.states.get(hs_id) if hs_id else None
        hs_val = self._read_float(hs_id) if hs_id else None
        self._update_meter_watch(now, active_kw, hs_val)
        closed = self.hour_meter.update(now, active_kw if grid_valid else None, hs_val,
                                        dt_util.as_local(self._last_seen(hs_state)) if hs_state is not None else None)
        if closed is not None:
            self.energy_this_hour_kwh = closed.kwh
            self._close_shadow_hour(closed.hour_start)
            self._record_consumption(closed.hour_start)
            self._record_plan_history(closed.hour_start)
            self._hour_dev_kwh = {}
            self.hass.async_create_task(self._async_process_hourly_rollover(now, closed))
        self._hour_key = now.strftime("%Y-%m-%dT%H")
        self.energy_this_hour_kwh = round(self.hour_meter.energy_this_hour_kwh, 4)
        self.hour_energy_source = self.hour_meter.source

        minutes = now.minute + now.second / 60.0
        self.short_run_kw = self.short_run_correction_kw(now)
        # 2.15.0: an on/off heater that is on now counts with its PLANNED energy for the rest of the
        # hour, not with full power – its thermostat switches it off again
        self.on_off_correction_kw = self._on_off_heater_correction_kw(now)
        self.energy_projected_kwh = round(self.energy_this_hour_kwh
                                          + max(0.0, self.grid_power_kw - self.short_run_kw - self.on_off_correction_kw)
                                          * (60.0 - minutes) / 60.0, 3)
        self.p_avg_60m_kw = self.hour_meter.avg_60min_kw(now)

        self.limiters.external_limit_a = self._read_float(cfg.get(CONF_EXTERNAL_LIMIT_SENSOR), max_age_s=timeout)
        self.hour_allowance_kwh = self.price_engine.hourly_energy_allowance_kwh(now.date())
        raw_now = self.limiters.calculate_tariff_limit_now_kw(
            self.price_engine.active_tariff_kw, self.energy_this_hour_kwh, minutes, target_kwh=self.hour_allowance_kwh
        )
        budget_kw, sensor_bad = self.limiters.evaluate_total_budget_kw(grid_valid, raw_now)
        # Safe mode is latched until the end of the clock hour: when the grid measurement comes
        # back mid-hour the energy of the missing period is unknown, so the safe budget is kept.
        # 2.13.0: no safe mode during the start-up grace period (HA restart: the meter reader
        # needs a few seconds to reconnect; the hour's energy is restored from storage). During
        # the grace period nothing is switched – no more power is granted, nothing is cut.
        # Safe mode is latched to the end of the hour only after a REAL outage (> 2 min while
        # running). With an hourly energy sensor the hour's energy is known, so safe mode is
        # released as soon as the measurement is back.
        hour_key_now = now.strftime("%Y-%m-%dT%H")
        if grid_valid:
            self._grid_seen_ok = True
            self._grid_missing_since = None
        elif self._grid_missing_since is None:
            self._grid_missing_since = now
        self._replan_when_outdoor_is_back()
        self.startup_wait = (not self._grid_seen_ok
                             and (now - self._started_at).total_seconds() < STARTUP_GRACE_S)
        missing_s = (now - self._grid_missing_since).total_seconds() if self._grid_missing_since else 0.0
        if sensor_bad and not self.startup_wait:
            if missing_s >= SAFE_MODE_LATCH_S:
                self._safe_mode_hour = hour_key_now
            self._safe_mode_since = self._safe_mode_since or now
        if not sensor_bad:
            if self._safe_mode_hour is not None and (
                    self._safe_mode_hour != hour_key_now or self.hour_energy_source == "hour_sensor"):
                self._safe_mode_hour = None
            if self._safe_mode_hour is None:
                self._safe_mode_since = None
        self.safe_mode_active = (sensor_bad and not self.startup_wait) or self._safe_mode_hour is not None
        self.safe_mode_sensor_ok = not sensor_bad
        if self.safe_mode_active and not sensor_bad:
            from .const import SAFE_MODE_MAX_KW
            budget_kw = min(budget_kw, SAFE_MODE_MAX_KW)
        self.limit_now_kw = budget_kw

        self.phase_currents = self.read_phase_currents(timeout)
        # Overload Acceptance: tolerate short/small overloads, then ramp back to the rated limit
        phase_limits = self.limiters.apply_overload_acceptance(self.phase_currents, dt_s) if grid_valid \
            else self.limiters.effective_phase_limits_a()
        phase_over = self.limiters.oa.any_limiting()
        self.warning_active = (self.energy_projected_kwh > self.hour_allowance_kwh) or phase_over

        self._update_day_counters(dt_s)
        self._update_mode_transitions(now)
        if self.booking_entity():
            # 2.25.0: booking calendar – read every few minutes; Mode / times follow its stays
            if self._booking_fetch_ts is None or (now - self._booking_fetch_ts).total_seconds() >= booking.FETCH_INTERVAL_S:
                self._booking_fetch_ts = now
                self.hass.async_create_task(self._async_update_booking(now))
            elif self._apply_booking(now):
                self.hass.async_create_task(self._async_reprice_and_replan())
        if self._follow_schedule():
            self.hass.async_create_task(self.async_settings_changed(immediate=True))
        self._update_pipes(now)
        self._track_ev_sessions(now)
        self._update_ev_cars(now, dt_s)
        self._update_ev_checks(now)
        self._update_appliances(now)
        self._update_simple_appliances(now)
        self._watch_temperature_settings(now)
        self._learn_warmup(now)
        self._reset_offsets_at_sleep()

        dist_inputs = []
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            planned_now = float(value_at(self.plans_15m.get(eid), self.slot_idx(now)) or 0.0)
            hw_safe = self.hotwater_safe_mode(eid, now)
            is_ev = d.get(CONF_DEVICE_TYPE) == DeviceType.EV_CHARGER
            ev_block = self.ev_charge_block(eid, d, now) if is_ev else None      # 2.28.0
            if hw_safe:
                planned_now = self.device_nominal_kw(d)
            if d.get(CONF_DEVICE_TYPE) == DeviceType.EV_CHARGER:
                planned_now = self.ev_planned_kw_now(
                    eid, d, float(value_at(self.ev_charge_plan(eid), self.slot_idx(now)) or 0.0))
            elif d.get(CONF_DEVICE_TYPE) == DeviceType.PIPE_HEATING:
                # 2.25.0: its thermostat or its quarter-hour plan – full power or nothing
                planned_now = self.device_nominal_kw(d) if self._pipe_want.get(eid) else 0.0
            dist_inputs.append({
                "entry_id": eid,
                "device_type": d[CONF_DEVICE_TYPE],
                "phase_pair": self.device_phase_pair(d),
                "nominal_power_kw": self.device_nominal_kw(d),
                "min_current_a": float((d.get(CONF_EV_MIN_CURRENT_A) or 6)),
                "live_power_kw": self.get_device_live_power_kw(eid),
                "dist_priority": self.dist_priority.get(eid, 5),
                "committed": self.committed.get(eid, False),
                "priority_now": (self.priority_now.get(eid, False) and not ev_block) or hw_safe,
                "preheat": is_ev and self.ev_preheating(eid),
                "planned_kw": planned_now,
                "heater_kind": d.get(CONF_HEATER_KIND, HEATER_ON_OFF),
                # EVs that the plan cannot finish in time may borrow spare capacity
                "opportunistic_need": self.plan_result.unmet.get(eid, 0.0) > 0.1 and not ev_block,
                # 2.24.0: a charging EV is topped up towards its optimal current from free room
                "opt_min_kw": self.ev_opt_range_kw(d)[0] if d.get(CONF_DEVICE_TYPE) == DeviceType.EV_CHARGER else 0.0,
                # 2.31.0: a running program that the limiters may pause
                **(self._limiter_input(eid, now) if d.get(CONF_DEVICE_TYPE) == DeviceType.APPLIANCE else {}),
            })
        # 2.26.0: what the rest of the house draws comes out of the budget before the committed devices.
        # Averaged over some minutes (like the EV's house load), so a short peak does not switch heaters;
        # a short known run (kettle) is left out as in the hour projection.
        self.uncontrolled_kw = 0.0
        if grid_valid:
            live = sum(x["live_power_kw"] for x in dist_inputs if x["committed"])
            self.uncontrolled_kw = round(self.ev_house_avg_kw(
                "_uncontrolled", now, self.grid_power_kw - self.short_run_kw - live), 3)
        self.allocations = self.distributor.distribute(dist_inputs, budget_kw, phase_limits, self.phase_currents,
                                                       uncontrolled_kw=self.uncontrolled_kw,
                                                       # 2.30.3: a tolerated overload turns nothing off
                                                       oa_state={ph: self.limiters.oa.state(ph) for ph in phase_limits}
                                                       if grid_valid else None,
                                                       rated_a=self.limiters.effective_phase_limits_a())
        if grid_valid:
            self.allocations = self._limiter_trial(
                dist_inputs, self.allocations, now, budget_kw, phase_limits,
                {ph: self.limiters.oa.state(ph) for ph in phase_limits}, self.limiters.effective_phase_limits_a())
        if self.startup_wait:
            # waiting for the first grid reading after start-up: send nothing
            return self._build_state_snapshot()

        for eid in list(self.device_entries):
            if not self.committed.get(eid, False):
                continue
            try:
                await self._actuate_device(now, eid, phase_limits, budget_kw)
            except Exception:  # noqa: BLE001 – one bad device must not stop the loop
                _LOGGER.exception("Actuation failed for %s", eid)
        await self._async_run_notifications(now)
        self._log_cycle(now, budget_kw)
        return self._build_state_snapshot()

    def _update_day_counters(self, dt_s: float) -> None:
        for eid in self.device_entries:
            kw = self.get_device_live_power_kw(eid)
            self._day_energy_kwh[eid] = self._day_energy_kwh.get(eid, 0.0) + kw * dt_s / 3600.0
            self._hour_dev_kwh[eid] = self._hour_dev_kwh.get(eid, 0.0) + kw * dt_s / 3600.0
            if kw > 0.1:
                self._day_runtime_h[eid] = self._day_runtime_h.get(eid, 0.0) + dt_s / 3600.0

    def _track_ev_sessions(self, now: datetime) -> None:
        """Plug-in time per EV: fixes the deadline for the minimum state of charge."""
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.EV_CHARGER:
                continue
            connected = self.ev_plugged_in(d)
            was = self._ev_was_connected.get(eid, False)
            if connected and (not was or self.ev_is_charging(eid, d)):
                self._ev_warm_ts[eid] = now           # 2.24.0: plugged in just now, or charging: warm battery
            if connected and not was:
                self.ev_session_start[eid] = now
                self.ev_min_since[eid] = None
                if self.ev_deadline_enabled.get(eid, True):
                    self.ev_default_finish_by(eid, only_past=True)      # 2.29.0: a new charge, an old time
                self.schedule_save()
                self.hass.async_create_task(self.async_run_planner())
            elif not connected and was:
                self.ev_session_start[eid] = None
                self.ev_min_since[eid] = None
                self.schedule_save()
            self._ev_was_connected[eid] = connected

    def _update_ev_checks(self, now: datetime) -> None:
        """Connector status vs. measurements (2.13.1). A disagreement is reported only when it has
        lasted EV_CHECK_DELAY_S, so the ramp-up after a start does not trigger it."""
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.EV_CHARGER:
                continue
            raw, text = self.ev_status(d)
            info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower()) if raw else None
            found = ev_checks(raw, text, info[1] if info else None,
                              self._read_float(d.get(CONF_POWER_SENSOR)), self._read_float(d.get(CONF_EV_CURRENT_SENSOR)),
                              self._read_float(d.get(CONF_EV_OFFERED_SENSOR)),
                              self._last_ev_target_a.get(eid) if self.committed.get(eid) else None,
                              bool(self.committed.get(eid)))
            since = self._ev_check_since.setdefault(eid, {})
            for code in list(since):
                if code not in found:
                    since.pop(code)
            for code in found:
                since.setdefault(code, now)
            self.ev_warnings[eid] = {c: m for c, m in found.items()
                                     if (now - since[c]).total_seconds() >= EV_CHECK_DELAY_S}

    def _update_mode_transitions(self, now: datetime) -> None:
        """Away -> Arriving (pre-heat started) -> Home (arrival time reached)."""
        if self.mode != self._mode_seen:             # changed by anyone: keep track of how long the house is empty
            if self.mode == GridMode.HOME:
                self.away_since = None
            elif self._mode_seen == GridMode.HOME:
                self.away_since, self.arrived_at = now, None
            self._mode_seen = self.mode
            self.schedule_save()
        if self.mode != GridMode.ARRIVING:
            self.arriving_auto = False
        if self.mode == GridMode.ARRIVING and self.arriving_auto and self._arrival_put_off(now):
            self._auto_mode_change(GridMode.AWAY, "the arrival time was removed" if self.arrival_time is None else
                                   f"the arrival is not until {dt_util.as_local(self.arrival_time):%a %d %b %H:%M}")
            self.arriving_auto = False
            self.schedule_save()
        if self.mode not in (GridMode.AWAY, GridMode.ARRIVING) or self.arrival_time is None:
            return
        if now >= self.arrival_time:
            self._auto_mode_change(GridMode.HOME, "the arrival time is reached")
            self.arrived_at = now
            self._end_trip(now)
            self.schedule_save()
            self.hass.async_create_task(self._async_reprice_and_replan())
            return
        if self.mode == GridMode.AWAY and self._warmup_begun(now):
            self._auto_mode_change(GridMode.ARRIVING, "heating for the arrival "
                                   f"{dt_util.as_local(self.arrival_time):%a %d %b %H:%M} has started")
            self.arriving_auto = True
            self.schedule_save()

    def _end_trip(self, now: datetime) -> None:
        """Mode becomes Home: the arrival is over, and so is the departure the trip began with. 2.30.3: a departure
        left behind told the plan (Mode Home, departure passed, no arrival) that everybody had left for good, so the
        rooms went to their out-of-town temperature at the arrival. A departure still to come is kept."""
        self.arrival_time = None
        if self.departure_time is not None and self.departure_time <= now:
            self.departure_time = None

    async def async_set_mode(self, mode: GridMode) -> None:
        """Mode changed by hand (the Mode select)."""
        self.booking_manual_change()                   # 2.25.0: until the next booking boundary
        self.mode = mode
        if mode == GridMode.HOME:
            self._end_trip(dt_util.now())
        await self.async_settings_changed(immediate=True)

    def _warmup_begun(self, now: datetime, ahead_h: float = 0.0) -> bool:
        """The plan heats a room for the arrival now (or within ``ahead_h``). 2.30.1: only the plan's own start of
        the warm-up counts – a raised setpoint can be cheap heat stored days before the arrival."""
        idx = self.slot_idx(now) + int(ahead_h * max(1, self.plan_spp))
        return any(s <= idx for e, s in self.plan_slots.warmup_start.items() if e in self.device_entries)

    ARRIVAL_NEAR_H = 24.0

    def _arrival_put_off(self, now: datetime) -> bool:
        """2.30.1: Power Controller changed to Arriving, but the arrival was removed or moved far ahead."""
        if self.arrival_time is None:
            return True
        return (bool(self.plan_slots.setpoints) and self.plan_slots.solver == "lp" and not self._warmup_begun(now, 1.0)
                and self.arrival_time - now > timedelta(hours=self.ARRIVAL_NEAR_H))

    def _auto_mode_change(self, mode: GridMode, why: str) -> None:
        """2.29.0: Power Controller changes Mode by itself – remembered for the notification."""
        now = dt_util.now()
        self.auto_mode = {"ts": now.isoformat(), "text": f"Mode changed from {self.mode.value} to {mode.value} at "
                                                         f"{now:%H:%M}: {why}."}
        _LOGGER.info("%s", self.auto_mode["text"])
        self.mode = mode

    def ev_default_finish_by(self, eid: str, only_past: bool = False) -> None:
        """2.29.0: a *Ready by* time that is missing or over becomes 08:00 the next day."""
        now = dt_util.now()
        cur = self.finish_by.get(eid)
        if (cur is None and not only_past) or (cur is not None and cur <= now):
            self.finish_by[eid] = (now + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
            self.schedule_save()

    async def async_set_temp_offset(self, eid: str, value: float) -> None:
        """The household's ± correction of a heating device's temperatures (2.15.0): added to
        comfort and eco, which themselves stay as configured. Replans and commands at once."""
        v = round(max(-TEMP_OFFSET_MAX, min(TEMP_OFFSET_MAX, float(value))) * 2) / 2
        if v:
            self.temp_offset[eid] = v
        else:
            self.temp_offset.pop(eid, None)
        await self.async_settings_changed(reprice=False, immediate=True)

    def _reset_offsets_at_sleep(self) -> None:
        """Corrections are reset when the room goes to sleep: the house (living rooms) or the
        bedroom itself – so a +1 °C from the evening does not carry into tomorrow."""
        changed = False
        for eid in list(self.device_entries):
            if self.device_cfg(eid).get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HEATING:
                continue
            asleep = self.mode != GridMode.AWAY and self.room_state_now(eid) == STATE_SLEEP
            if asleep and not self._sleep_seen.get(eid, True) and self.temp_offset.get(eid):
                _LOGGER.info("%s: temperature correction %+.1f °C reset (sleeping)", eid, self.temp_offset[eid])
                self.temp_offset.pop(eid, None)
                changed = True
            self._sleep_seen[eid] = asleep
        if changed:
            self.schedule_save()
            self.hass.async_create_task(self.async_settings_changed(reprice=False, immediate=True))

    def _on_off_heater_correction_kw(self, now: datetime) -> float:
        """Live power of committed on/off heaters above their planned energy rate this slot."""
        total = 0.0
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if (d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HEATING or not self.committed.get(eid)
                    or d.get(CONF_HEATER_KIND, HEATER_ON_OFF) != HEATER_ON_OFF or self.priority_now.get(eid)):
                continue
            planned = float(value_at(self.plans_15m.get(eid), self.slot_idx(now)) or 0.0)
            total += max(0.0, self.get_device_live_power_kw(eid) - planned)
        return round(total + self._limiter_excess_kw(), 3)

    WARMUP_EVAL_S = 600            # the comfort start is judged within its first 10 minutes

    def _comfort_at(self, eid: str, ts: datetime) -> bool | None:
        ser = self._comfort_series.get(eid)
        if not ser:
            return None
        start, mask = ser
        i = int((ts - start.replace(minute=0, second=0, microsecond=0)).total_seconds() // 3600)
        return mask[i] if 0 <= i < len(mask) else None

    def _learn_warmup(self, now: datetime) -> None:
        """Learned warm-up margin (2.15.0): at the start of a comfort period, how far below the
        comfort temperature is the room? Too cold -> the zone starts earlier next time; warm in time
        -> slowly later again. Skipped when the plan already knew it could not make it (capacity),
        with open windows, in Away mode, or while power is limited."""
        if self.mode == GridMode.AWAY or self.warning_active:
            return
        hour = now.replace(minute=0, second=0, microsecond=0)
        if (now - hour).total_seconds() > self.WARMUP_EVAL_S:
            return
        short: dict[str, float] = {}
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HEATING or not self.committed.get(eid):
                continue
            if not (self._comfort_at(eid, now) and self._comfort_at(eid, hour - timedelta(minutes=30)) is False):
                continue
            zid = d.get(CONF_ZONE_ID) or "default_zone"
            if self._warmup_seen.get(zid) == hour.isoformat():
                continue
            if self.floor_in_room(eid):
                continue                       # 2.30.1: the floor's temperature is not the room's
            if self.zone_opening_block(zid) or self.zone_modes_off_normal(zid) or self.zone_other_heat_block(zid, now):
                continue                       # 2.18.0: also not while a heater is in another mode / fan
            comfort = self._read_float(d.get(CONF_COMFORT_TEMP_ENTITY))
            comfort = comfort + self.temp_offset.get(eid, 0.0) if comfort is not None else None
            room = self._read_float(d.get(CONF_ROOM_TEMP_SENSOR))
            if comfort is None or room is None:
                continue
            pred = value_at(self.plan_result.predicted_temps.get(eid), max(0, self.plan_idx(now) - 1))
            # 2.24.0: the plan may now land within the comfort tolerance – only a plan that expected
            # to miss even that knew it could not make it
            if pred is not None and float(pred) < comfort - max(0.0, float(self.control.comfort_tolerance_c)) - 0.3:
                continue                       # the plan knew it could not make it (e.g. capacity)
            short[zid] = max(short.get(zid, -99.0), comfort - room)
        for zid, sf in short.items():
            self._warmup_seen[zid] = hour.isoformat()
            new = update_warmup_margin(self.warmup_margin.get(zid, 0), sf)
            _LOGGER.info("Warm-up %s: %.1f °C below comfort at the start -> margin %s min (was %s)",
                         zid, sf, new, self.warmup_margin.get(zid, 0))
            if new != self.warmup_margin.get(zid, 0):
                self.warmup_margin[zid] = new
                self.schedule_save()

    TEMP_SETTING_KEYS = (CONF_COMFORT_TEMP_ENTITY, CONF_ECO_TEMP_ENTITY, CONF_OOT_TEMP_ENTITY,
                         CONF_NOMINAL_TEMP_ENTITY, CONF_MIN_TEMP_ENTITY)
    SETTING_SETTLE_S = 15          # wait until the value has stopped changing (e.g. several + presses)

    def _watch_temperature_settings(self, now: datetime) -> None:
        """Comfort / eco / out-of-town / hot-water temperatures are entities chosen by the user
        (e.g. input_number). A change replans within ~15 s and sends the new setpoint at once
        (2.15.0) instead of waiting for the next hourly plan."""
        sig = tuple((eid, k, self._read_float(self.device_cfg(eid).get(k)))
                    for eid in sorted(self.device_entries) for k in self.TEMP_SETTING_KEYS
                    if self.device_cfg(eid).get(k))
        if self._temp_sig is None:
            self._temp_sig = sig
            return
        if sig != self._temp_sig:
            self._temp_sig = sig
            self._temp_changed_at = now
            return
        if self._temp_changed_at is not None and (now - self._temp_changed_at).total_seconds() >= self.SETTING_SETTLE_S:
            self._temp_changed_at = None
            _LOGGER.info("Temperature setting changed – replanning")
            self.hass.async_create_task(self.async_settings_changed(reprice=False, immediate=True))

    def _can_switch(self, eid: str, now: datetime, min_s: int) -> bool:
        last = self._last_switch_ts.get(eid)
        return last is None or (now - last).total_seconds() >= min_s

    async def _actuate_device(self, now: datetime, eid: str, phase_limits: dict[str, float], budget_kw: float) -> None:
        d = self.device_cfg(eid)
        dtype = DeviceType(d[CONF_DEVICE_TYPE])
        alloc = self.allocations.get(eid)
        if dtype == DeviceType.EV_CHARGER:
            await self._actuate_ev_charger(now, eid, d, phase_limits, budget_kw)
            return
        if dtype == DeviceType.APPLIANCE:
            self._actuate_appliance(now, eid)
            return
        target = d.get(CONF_TARGET_ENTITY)
        if not target or alloc is None:
            return
        blocked = alloc.status == DistStatus.HOLD and alloc.reason == "blocked"
        shed = self.warning_active and alloc.status == DistStatus.HOLD
        allowed = alloc.allowed_kw > 0.0
        if dtype == DeviceType.CLIMATE_HEATING:
            await self._actuate_climate_heating(now, eid, d, target, blocked or shed)
        elif dtype == DeviceType.CLIMATE_HOTWATER:
            if self.hotwater_safe_mode(eid, now) and not (self.warning_active and not allowed):
                # tank temperature unknown for 2 h: heat, whatever the old reading says.
                # Only an overload (fuse / capacity warning) may still hold it back.
                await self._actuate_hotwater(now, eid, d, target, True, False, safe=True)
                return
            await self._actuate_hotwater(now, eid, d, target, allowed, blocked or shed)
        elif dtype == DeviceType.SWITCH:
            await self._actuate_switch(now, eid, target, allowed, force=self.warning_active and not allowed)
        elif dtype == DeviceType.PIPE_HEATING:
            await self._actuate_pipe(now, eid, d, target, allowed, blocked)

    def _climate_setpoint(self, entity_id: str | None) -> float | None:
        st = self.hass.states.get(entity_id) if entity_id else None
        if st is None or st.state in ("unavailable", "unknown"):
            return None
        if st.state == "off":
            return -100.0   # switched off -> no consumption in the forecast
        try:
            return float(st.attributes.get("temperature"))
        except (TypeError, ValueError):
            return None

    def plan_idx(self, now: datetime | None = None) -> int:
        """Index of the current hour in plans made at xx:59 (fixes the <=2.5.0 off-by-one)."""
        return plan_index(self.plan_start, now or dt_util.now())

    def _planned_setpoint(self, eid: str) -> float | None:
        """Planned setpoint for the CURRENT CLOCK HOUR (highest quarter of the hour), so the
        plan changes a device's setpoint at most once per hour even with 15-minute planning."""
        sp = value_at(self.plan_result.setpoints.get(eid), self.plan_idx())
        if sp is None:
            sp = value_at(self.plan_slots.setpoints.get(eid), self.slot_idx())
        return float(sp) if sp is not None else None

    def zone_seed(self, zid: str) -> tuple[float, float] | None:
        cfg = self.zone_cfg.get(zid)
        if not cfg:
            return None
        if self.zone_is_floor(zid):             # 2.22.0: the zone's temperature is a heated floor's
            return seed_floor_parameters(cfg.get("area", 30.0))
        return seed_thermal_parameters(cfg.get("area", 30.0), cfg.get("insulation", InsulationClass.STANDARD))

    # ------------------------------------------------------------------ floor heating (2.22.0)
    def is_floor(self, eid: str) -> bool:
        d = self.device_cfg(eid)
        return d.get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING and bool(d.get(CONF_FLOOR_SENSOR_MODE))

    def zone_devices(self, zid: str) -> list[str]:
        return [eid for eid in self.device_entries
                if self.device_cfg(eid).get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING
                and (self.device_cfg(eid).get(CONF_ZONE_ID) or "default_zone") == zid]

    def zone_is_floor(self, zid: str) -> bool:
        """The zone IS a heated floor (a bathroom): all its heaters are controlled by a floor sensor. 2.30.1: one
        floor heater among other heaters no longer turns the whole room into a floor."""
        devs = self.zone_devices(zid)
        return bool(devs) and all(self.is_floor(e) for e in devs)

    def floor_in_room(self, eid: str) -> bool:
        """2.30.1: a floor thermostat in a room that other heaters heat too. Its floor sensor never describes the room."""
        return self.is_floor(eid) and not self.zone_is_floor(self.device_cfg(eid).get(CONF_ZONE_ID) or "default_zone")

    def zone_temp_devices(self, zid: str) -> list[str]:
        """The heaters whose room temperature sensor describes the zone."""
        return [e for e in self.zone_devices(zid) if not self.floor_in_room(e)]

    def zone_room_temp(self, zid: str) -> float | None:
        """2.30.1: the zone's one temperature, for the plan, the learning and the panel (mean when its heaters
        have different thermometers)."""
        temps = [self._read_float(self.device_cfg(e).get(CONF_ROOM_TEMP_SENSOR)) for e in self.zone_temp_devices(zid)]
        temps = [t for t in temps if t is not None]
        return sum(temps) / len(temps) if temps else None

    def floor_temp_c(self, eid: str) -> float | None:
        """The floor's temperature: the configured floor sensor. (A thermostat that regulates on the floor may well
        show the AIR as its own current temperature.) That one only when the sensor has no value."""
        return self._room_temp_now(eid)

    def _learn_floor(self, eid: str, now: datetime) -> None:
        """2.30.1: how much power it takes to hold this floor (every minute)."""
        last, self._floor_tick[eid] = self._floor_tick.get(eid), now
        kw, src = self.device_power(eid)
        d = self.device_cfg(eid)
        floor, room = self.floor_temp_c(eid), self.zone_room_temp(d.get(CONF_ZONE_ID) or "default_zone")
        if last is None or src == "assumed" or floor is None or room is None:
            return
        self.floor_models.setdefault(eid, FloorModel()).update(
            kw, floor, room, self.outdoor_now(), (now - last).total_seconds() / 3600.0, self.device_nominal_kw(d))

    def floor_hold_kw(self, eid: str) -> float | None:
        """For the panel: the power it takes to hold the floor as warm as it is now."""
        d = self.device_cfg(eid)
        floor, room = self.floor_temp_c(eid), self.zone_room_temp(d.get(CONF_ZONE_ID) or "default_zone")
        if not self.floor_in_room(eid) or floor is None or room is None:
            return None
        return round(self.floor_models.get(eid, FloorModel()).hold_kw(floor, room, self.outdoor_now(), self.device_nominal_kw(d)), 2)

    # ------------------------------------------------------------------ doors & windows (2.23.0)
    def zone_outer_sensors(self, zid: str) -> list[str]:
        """The zone's outdoor windows/doors (its sensors, without those defined as inner doors)."""
        return zone_doors.outer_sensors(self.zone_windows.get(zid) or [], self.inner_doors)

    def zone_name(self, zid: str) -> str:
        return str((self.zone_cfg.get(zid) or {}).get("name") or zid)

    def zone_air_temp(self, zid: str) -> float | None:
        """The zone's air temperature for comparing with a neighbour: the room sensors' mean; for a
        floor-heating zone its air sensor (the floor is warmer than any room)."""
        devs = self.zone_devices(zid)
        if self.zone_is_floor(zid):
            return next((t for t in (self.air_temp_c(e) for e in devs) if t is not None), None)
        return self.zone_room_temp(zid)

    def _sensor_name(self, ent: str) -> str:
        st = self.hass.states.get(ent)
        return str(st.attributes.get("friendly_name") or ent) if st is not None else ent

    def zone_opening_block(self, zid: str) -> str | None:
        """Why the zone must not learn now (an outdoor opening open, or an inner door open to a
        zone with another temperature), None when nothing is open that matters."""
        inner = []
        for sensor, other in zone_doors.zone_doors(zid, self.inner_doors):
            st = self.hass.states.get(sensor)
            if st is not None and st.state == "on":
                inner.append((self._sensor_name(sensor), self.zone_name(other), self.zone_air_temp(other)))
        return zone_doors.learning_block(self.open_windows(self.zone_outer_sensors(zid)), inner,
                                         self.zone_air_temp(zid))

    def zone_other_heat_block(self, zid: str, now: datetime) -> str | None:
        """2.29.0: why a zone with a fireplace (or other heat that is not controlled) must not learn now."""
        kind = (self.zone_cfg.get(zid) or {}).get("other_heat") or OTHER_HEAT_NONE
        if kind == OTHER_HEAT_EMPTY:
            if self.mode == GridMode.HOME:
                return "Other heat source: learns only when the house is empty"
            if self.away_since is not None and now - self.away_since < timedelta(hours=EMPTY_AFTER_H):
                return f"Other heat source: learns from {EMPTY_AFTER_H:g} hours after the house became empty"
        elif kind == OTHER_HEAT_PAUSE:
            watch = self.external_heat.get(zid)
            if watch is not None and watch.active(now):
                return f"Heat from another source (e.g. a fireplace) until about {dt_util.as_local(watch.until):%H:%M}"
        return None

    def zone_window_hold(self, zid: str, now: datetime) -> bool:
        """Heaters held at eco: an outdoor window/door open at least the eco-hold delay."""
        open_for = []
        for ent in self.zone_outer_sensors(zid):
            if ent in self.eco_hold_off:              # a window used for airing: learning pauses, no eco
                continue
            st = self.hass.states.get(ent)
            changed = getattr(st, "last_changed", None) if st is not None else None
            if st is not None and st.state == "on" and changed is not None:
                open_for.append((now - changed).total_seconds())
        return zone_doors.window_hold(open_for, float(self.control.window_eco_hold_min) * 60.0)

    @staticmethod
    def _parse_panel_ui(raw: Any) -> dict[str, bool]:
        ui = dict(PANEL_UI_DEFAULTS)
        if isinstance(raw, dict):
            ui.update({k: bool(v) for k, v in raw.items() if k in PANEL_UI_DEFAULTS})
            for place in ("head", "ov"):               # 2.29.1: until chosen, Priority is shown where Mode is
                if f"{place}_priority" not in raw:
                    ui[f"{place}_priority"] = ui[f"{place}_mode"]
        return ui

    def set_panel_ui(self, values: dict) -> dict[str, bool]:
        """2.25.4: which Mode / Occupancy controls the panel shows (header menus, Overview buttons)."""
        self.panel_ui = self._parse_panel_ui({**self.panel_ui, **(values or {})})
        self.schedule_save()
        return dict(self.panel_ui)

    @staticmethod
    def _parse_priority_off(raw: Any) -> list[str]:
        """Known profiles only, in their normal order; Normal can always be chosen."""
        raw = raw if isinstance(raw, (list, tuple, set)) else []
        return [p.value for p in PriorityProfile if p != PriorityProfile.NORMAL and p.value in raw]

    async def async_set_priority_off(self, off: list) -> list[str]:
        """2.29.2: the priority profiles that are not offered. If the one in use is among them, Normal is used."""
        self.priority_off = self._parse_priority_off(off)
        if self.priority_profile.value in self.priority_off:
            self.priority_profile = PriorityProfile.NORMAL
            await self.async_settings_changed(reprice=False)
        else:
            self.schedule_save()
            self.async_update_listeners()             # the select shows its new options at once
        return list(self.priority_off)

    async def async_set_inner_doors(self, doors: list, eco_hold_off: list | None = None) -> list[dict]:
        self.inner_doors = zone_doors.parse_doors(doors, set(self.zones))
        if eco_hold_off is not None:
            self.eco_hold_off = {str(x) for x in eco_hold_off if str(x).startswith("binary_sensor.")}
        _LOGGER.info("Inner doors: %s; no eco hold for: %s", self.inner_doors, sorted(self.eco_hold_off))
        self.schedule_save()
        self.async_set_updated_data(self._build_state_snapshot())
        return self.inner_doors

    async def async_set_outer_openings(self, outer: dict[str, list]) -> None:
        """2.25.0: a zone's outdoor windows / doors from the panel – stored in the zone's own settings
        (its config entry, as when set in the zone form). Zones not in ``outer`` are left alone."""
        for zid, sensors in (outer or {}).items():
            if zid not in self.zones:
                raise ValueError(f"Unknown zone {zid!r}")
            new = [str(s) for s in dict.fromkeys(sensors or []) if str(s).startswith("binary_sensor.")]
            entry = None
            for e in self.hass.config_entries.async_entries(DOMAIN):
                d = {**e.data, **e.options}
                if d.get("entry_type", ENTRY_TYPE_HUB) in (ENTRY_TYPE_HUB, ENTRY_TYPE_ZONE) and d.get(CONF_ZONE_ID) == zid:
                    entry = e
                    break
            if entry is None:
                raise ValueError(f"No settings found for zone {zid!r}")
            self.zone_windows[zid] = list(new)
            if zid in self.zone_cfg:
                self.zone_cfg[zid]["window"] = list(new)
            if window_list({**entry.data, **entry.options}.get(CONF_WINDOW_SENSOR)) != new:
                self.hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_WINDOW_SENSOR: new})
        _LOGGER.info("Outdoor openings: %s", {z: self.zone_windows.get(z) for z in outer or {}})

    def air_temp_c(self, eid: str) -> float | None:
        """The room air around a heated floor (its own air sensor), None when missing / silent 3 h."""
        ent = self.device_cfg(eid).get(CONF_AIR_TEMP_SENSOR)
        if not ent or self._silent_s(ent, dt_util.now()) > ROOM_TEMP_SILENT_S:
            return None
        return self._read_float(ent)

    def zone_ref_temp(self, zid: str, t_out: float) -> float:
        """What the zone loses heat to: the air for a floor zone (assumed 20 °C without a sensor),
        else the outdoor temperature."""
        if not self.zone_is_floor(zid):
            return t_out
        airs = [a for a in (self.air_temp_c(e) for e in self.zone_devices(zid)) if a is not None]
        return sum(airs) / len(airs) if airs else FLOOR_DEFAULT_AIR_C

    async def async_thermal_model(self, zone_id: str, action: str, heat_capacity_kwh_per_c: float | None = None,
                                  heat_loss_w_per_c: float | None = None, freeze: bool | None = None) -> None:
        """reset | set | freeze | unfreeze a zone's thermal model (service power_controller.thermal_model)."""
        from .thermodynamics import params_from_physical

        zone = self.zones.get(zone_id)
        if zone is None:
            raise ValueError(f"Unknown thermal zone {zone_id}")
        if action == "reset":
            seed = self.zone_seed(zone_id)
            if seed:
                zone.seed_alpha, zone.seed_beta = seed
            zone.reset()
        elif action == "set":
            cur = zone.summary()
            alpha, beta = params_from_physical(
                heat_capacity_kwh_per_c if heat_capacity_kwh_per_c is not None else cur["heat_capacity_kwh_per_c"],
                heat_loss_w_per_c if heat_loss_w_per_c is not None else cur["heat_loss_w_per_c"])
            zone.set_manual(alpha, beta, freeze=True if freeze is None else bool(freeze))
        elif action == "freeze":
            zone.frozen = True
        elif action == "unfreeze":
            zone.frozen = False
        else:
            raise ValueError(f"Unknown action {action}")
        self.schedule_save()
        await self.async_run_planner()
        await self.async_request_refresh()

    def thermal_zones_payload(self) -> list[dict]:
        out = []
        for zid, zone in self.zones.items():
            cfg = self.zone_cfg.get(zid, {})
            devs = [eid for eid in self.device_entries
                    if self.device_cfg(eid).get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING
                    and (self.device_cfg(eid).get(CONF_ZONE_ID) or "") == zid]
            room_temp = self.zone_room_temp(zid)
            wins = window_list(cfg.get("window"))
            open_wins = self.open_windows(self.zone_outer_sensors(zid))
            pred = None
            for e in self.zone_temp_devices(zid):
                p = self.plan_result.predicted_temps.get(e)
                if p:
                    pred = p[:24]
                    break
            out.append({
                "zone_id": zid, "name": cfg.get("name") or zid, "area_m2": cfg.get("area"),
                "insulation": str(cfg.get("insulation") or ""),
                "devices": [{"entry_id": e, "name": self.device_entries[e].title,
                             "heating_coefficient": float(self.device_cfg(e).get(CONF_HEATING_COEFFICIENT, 1.0)),
                             "cop_now": self.cop_now(e),
                             "floor_now": self.floor_temp_c(e) if self.floor_in_room(e) else None,
                             "floor_hold_kw": self.floor_hold_kw(e),
                             "heater_kind": self.device_cfg(e).get(CONF_HEATER_KIND, HEATER_ON_OFF)} for e in devs],
                "room_temp": round(room_temp, 2) if room_temp is not None else None,
                "room_entity": next((x for x in (self.device_cfg(e).get(CONF_ROOM_TEMP_SENSOR)
                                                 for e in self.zone_temp_devices(zid)) if x), None),      # 2.30.3
                "air_entity": next((self.device_cfg(e).get(CONF_AIR_TEMP_SENSOR) for e in self.zone_devices(zid)
                                    if self.air_temp_c(e) is not None), None),
                "floor": self.zone_is_floor(zid),                        # 2.22.0
                "air_temp": (lambda a: round(a, 2) if a is not None else None)(
                    next((self.air_temp_c(e) for e in self.zone_devices(zid) if self.air_temp_c(e) is not None), None)),
                "window_sensor": wins[0] if wins else None, "window_sensors": wins,
                "window_open": bool(open_wins), "windows_open": open_wins,
                # 2.23.0
                "outer_sensors": self.zone_outer_sensors(zid),
                "outer": [{"sensor": s_, "name": self._sensor_name(s_), "eco_hold": s_ not in self.eco_hold_off}
                          for s_ in self.zone_outer_sensors(zid)],
                "inner_doors": [{"sensor": s_, "name": self._sensor_name(s_), "neighbour": o_,
                                 "neighbour_name": self.zone_name(o_),
                                 "open": bool(self.hass.states.get(s_) and self.hass.states.get(s_).state == "on")}
                                for s_, o_ in zone_doors.zone_doors(zid, self.inner_doors)],
                "learning_block": self.zone_opening_block(zid) or self.zone_other_heat_block(zid, dt_util.now()),
                "other_heat": cfg.get("other_heat") or OTHER_HEAT_NONE,
                "window_hold": self.zone_window_hold(zid, dt_util.now()),
                "predicted_24h": pred,
                "warmup_margin_min": self.warmup_margin.get(zid, 0),
                **zone.summary(),
            })
        return out

    async def async_hotwater_model(self, device_id: str, action: str, loss_w_per_c: float | None = None,
                                   daily_kwh: float | None = None, freeze: bool | None = None) -> None:
        """reset | set | freeze | unfreeze a hot-water tank model (service power_controller.hotwater_model)."""
        tank = self.tanks.get(device_id)
        if tank is None:
            raise ValueError(f"No hot-water model for {device_id} (needs a water temperature and a power sensor)")
        if action == "reset":
            tank.reset()
        elif action == "set":
            tank.set_manual(loss_w_per_c, daily_kwh, freeze=True if freeze is None else bool(freeze))
        elif action == "freeze":
            tank.frozen = True
        elif action == "unfreeze":
            tank.frozen = False
        else:
            raise ValueError(f"Unknown action {action}")
        self.schedule_save()
        await self.async_run_planner()
        await self.async_request_refresh()

    def hotwater_models_payload(self) -> list[dict]:
        out = []
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HOTWATER:
                continue
            tank = self.tanks.get(eid)
            base = {"device_id": eid, "name": self.device_entries[eid].title,
                    "water_temp": self._read_float(d.get(CONF_WATER_TEMP_SENSOR)),
                    "water_entity": d.get(CONF_WATER_TEMP_SENSOR),
                    "has_temp_sensor": bool(d.get(CONF_WATER_TEMP_SENSOR)), "has_power_sensor": bool(d.get(CONF_POWER_SENSOR))}
            out.append({**base, **(tank.summary() if tank else {"status": "no_model"})})
        return out

    # ------------------------------------------------------------------ household appliances
    @staticmethod
    def _local_now() -> datetime:
        return dt_util.now()

    def _appliance_entities(self, device_id: str) -> list[Ent]:
        """The entities in use of a Home Assistant device (disabled ones are left out)."""
        return [Ent(e.entity_id, e.platform, e.translation_key or "", tuple(str(x) for x in (e.capabilities or {}).get("options") or ()))
                for e in er.async_entries_for_device(er.async_get(self.hass), device_id)]

    def appliance_roles(self, eid: str) -> dict[str, str]:
        """Role -> entity id. 2.31.0: a machine Power Controller knows needs only its device. For the others the
        choices in the configuration win; the rest is found in the entities of the device (Home Connect Alt naming)."""
        ctl = self.appliance_control(eid)
        if ctl is not None:
            return dict(ctl.roles)
        d = self.device_cfg(eid)
        roles = self._appl_roles.get(eid)
        if roles is None:
            roles = {}
            dev_id = d.get(CONF_APPLIANCE_DEVICE)
            if dev_id:
                try:
                    reg = er.async_get(self.hass)
                    ents = [(e.entity_id, f"{e.translation_key or ''} {e.original_name or ''}")
                            for e in er.async_entries_for_device(reg, dev_id)]
                    roles = detect_roles(ents)
                except Exception:  # noqa: BLE001
                    _LOGGER.debug("Could not read the entities of device %s", dev_id, exc_info=True)
            self._appl_roles[eid] = roles
        out = dict(roles)
        for role, key in APPLIANCE_ROLE_CONF.items():
            if d.get(key):
                out[role] = d[key]
        return out

    def appliance_status(self, eid: str, now: datetime | None = None) -> dict[str, Any]:
        now = now or dt_util.now()
        ctl = self.appliance_control(eid)
        if ctl is not None:
            return self._control_status(eid, ctl, now)
        d = self.device_cfg(eid)
        r = self.appliance_roles(eid)

        def st(role):
            ent = r.get(role)
            s_ = self.hass.states.get(ent) if ent else None
            return s_ if s_ is not None and s_.state not in ("unknown", "unavailable") else None
        extra = lambda key: tuple(x.strip() for x in str(d.get(key) or "").split(",") if x.strip())  # noqa: E731
        op = st("operation_state")
        raw = op.state if op else None
        cls = appl_classify(raw, extra(CONF_APPL_RUNNING_STATES), extra(CONF_APPL_DELAYED_STATES))
        prog_st = st("active_program") or st("selected_program")
        temp_st = st("temperature")
        # 2.14.0: the register key includes the washing temperature (energy depends on it)
        program = program_key(prog_st.state if prog_st else None, temp_st.state if temp_st else None)
        start_at = None
        s_in = st("start_in")
        if s_in is not None:
            h = parse_duration_h(s_in.state, s_in.attributes.get("unit_of_measurement"))
            if h:
                start_at = now + timedelta(hours=h)
        fin = st("finish_at")
        finish_at = parse_timestamp(fin.state, now) if fin else None
        rem = st("remaining")
        remaining_h = parse_duration_h(rem.state, rem.attributes.get("unit_of_measurement")) if rem else None
        if remaining_h is None and finish_at is not None and cls == "running":
            remaining_h = max(0.0, (finish_at - now).total_seconds() / 3600)
        model = self.appliances.get(eid)
        stats = model.stats(program) if model else None
        if start_at is None and cls == "delayed" and finish_at is not None and stats:
            start_at = finish_at - timedelta(hours=stats.duration_h)       # fall back to finish − duration
        if finish_at is None and start_at is not None and stats:
            finish_at = start_at + timedelta(hours=stats.duration_h)
        pr = st("progress")
        try:
            progress = float(pr.state) if pr else None
        except ValueError:
            progress = None
        return {"state": raw, "state_class": cls, "program": program,
                "program_name": model.label(program) if model else program, "start_at": start_at,
                "finish_at": finish_at, "remaining_h": remaining_h, "progress": progress, "roles": r,
                "expected_kwh": round(stats.kwh, 3) if stats else None,
                "expected_duration_h": round(stats.duration_h, 3) if stats else None,
                "learned": bool(stats and stats.runs),
                "source": ("manual" if stats and stats.manual else "learned" if stats and stats.runs else "default")}

    def appliance_expected_15m(self, eid: str) -> list[float]:
        """Expected load (kW per 15 min, 288 values from the start of the plan). 2.26.0: the plan made at
        hh:59 starts with the next hour – counted from the ending hour, a running program came one hour late."""
        model = self.appliances.get(eid)
        if model is None:
            return []
        now = dt_util.now()
        s_ = self.appliance_status(eid, now)
        start = self.occ_start or now.replace(minute=0, second=0, microsecond=0)
        load = model.expected_load(now, start, PLANNING_HORIZON_HOURS * 4, 0.25, s_["state_class"], s_["program"],
                                   s_["start_at"], s_["remaining_h"], s_["progress"])
        return self._limiter_reserve(eid, load, start, now)

    # ------------------------------------------------------------------ simple appliances (2.14.0)
    def _sa_running_now(self, d: dict[str, Any]) -> bool:
        """In use = power flows. With a power sensor (typically a smart plug, which is always ON)
        only the measured power counts: more than 30 % of the power per run. The optional on/off
        entity is used only when there is no power sensor reading."""
        kw = self._read_float(d.get(CONF_POWER_SENSOR))
        if kw is not None:
            return kw > SA_RUNNING_FRACTION * float(d.get(CONF_NOMINAL_POWER_KW) or 1.0)
        st_ent = d.get(CONF_SA_STATE_ENTITY)
        st = self.hass.states.get(st_ent) if st_ent else None
        if st is not None and st.state not in ("unknown", "unavailable"):
            return st.state.lower() in ("on", "running", "true", "heating", "brewing", "busy")
        return False

    def _update_simple_appliances(self, now: datetime) -> None:
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.SIMPLE_APPLIANCE:
                continue
            if self._sa_running_now(d):
                self._sa_started.setdefault(eid, now)
            else:
                self._sa_started.pop(eid, None)

    def simple_status(self, eid: str, now: datetime | None = None) -> dict[str, Any]:
        """A simple appliance (coffee maker, kettle …): is it running, how long is a run and what
        is left. Duration = energy per run / power per run."""
        now = now or dt_util.now()
        d = self.device_cfg(eid)
        kw = max(0.05, float(d.get(CONF_NOMINAL_POWER_KW) or 1.0))
        run_kwh = max(0.0, float(d.get(CONF_SA_RUN_KWH) or 0.0))
        dur_h = run_kwh / kw
        running = self._sa_running_now(d)
        started = self._sa_started.get(eid) if running else None
        elapsed_h = max(0.0, (now - started).total_seconds() / 3600) if started else 0.0
        remaining_h = max(0.0, dur_h - elapsed_h) if running else 0.0
        return {"running": running, "power_kw": kw, "run_kwh": run_kwh, "duration_h": round(dur_h, 3),
                "runs_per_day": float(d.get(CONF_SA_RUNS_PER_DAY) or 0.0),
                "daily_kwh": round(run_kwh * float(d.get(CONF_SA_RUNS_PER_DAY) or 0.0), 3),
                "short": dur_h <= SA_SHORT_RUN_H, "started": started, "remaining_h": round(remaining_h, 3),
                "rest_kwh": round(kw * remaining_h, 3)}

    def short_run_correction_kw(self, now: datetime) -> float:
        """How much of the grid power right now is a SHORT known run that ends soon (kettle,
        coffee maker): the hour projection counts only its remaining energy instead of its power
        until the end of the hour, so a 3-minute run does not trigger capacity protection."""
        minutes_left = max(1.0, 60.0 - (now.minute + now.second / 60.0))
        total = 0.0
        for eid in self.device_entries:
            if self.device_cfg(eid).get(CONF_DEVICE_TYPE) != DeviceType.SIMPLE_APPLIANCE:
                continue
            st = self.simple_status(eid, now)
            if not (st["running"] and st["short"]):
                continue
            live = self.get_device_live_power_kw(eid)
            rest_in_hour = live * min(st["remaining_h"], minutes_left / 60.0)
            total += max(0.0, live - rest_in_hour / (minutes_left / 60.0))
        return round(total, 3)

    def _update_appliances(self, now: datetime) -> None:
        """Learn the program register and replan when a program is set/started/ended."""
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.APPLIANCE:
                continue
            model = self.appliances.setdefault(eid, ApplianceModel(device_id=eid))
            s_ = self.appliance_status(eid, now)
            power = self._read_float(d.get(CONF_POWER_SENSOR))
            ctl = self.appliance_control(eid)
            if ctl is not None:
                self._update_appliance_control(eid, ctl, model, s_, now)
                self._limiter_follow(eid, ctl, model, s_, now)
                self._limiter_learn_rest(eid, model, s_)
            counter = self._read_float(ctl.roles.get("energy_total")) if ctl is not None else None
            # a run must not end because the cloud was away for a minute; after 15 min it ended when the contact did
            cls, at = s_["state_class"], now
            if not s_.get("offline"):
                self._appl_offline.pop(eid, None)
            elif model.run_start and not model.hold and now - self._appl_offline.setdefault(eid, now) > timedelta(minutes=15):
                cls, at = "idle", self._appl_offline[eid]
            done = model.update(at, cls, s_["program"], power, counter, paused=bool(s_.get("paused")))
            if done:
                used = f"{done['kwh']:.2f} kWh" if done["kwh"] is not None else "energy that is not measured"
                _LOGGER.info("Appliance %s: %s used %s in %.1f h", self.device_entries[eid].title, done["program"], used,
                             done["duration_h"])
                self.schedule_save()
            start_key = s_["start_at"].replace(second=0, microsecond=0) if s_["start_at"] else None
            key = (s_["state_class"], s_["program"])
            last = self._appl_last.get(eid)
            moved = bool(last and last[2] and start_key and abs((last[2] - start_key).total_seconds()) > 600)
            if last is None or last[:2] != key or moved:
                self._appl_last[eid] = (*key, start_key)
                if last is not None:
                    self.hass.async_create_task(self.async_run_planner())

    async def async_appliance_program(self, device_id: str, action: str, program: str | None = None,
                                      kwh: float | None = None, duration_h: float | None = None,
                                      name: str | None = None) -> None:
        """set | name | delete | reset (all) for an appliance's program register.
        ``name`` gives the program its own display name (e.g. the code "22" -> "Bomull 40")."""
        model = self.appliances.get(device_id)
        if model is None:
            raise ValueError(f"{device_id} is not a household appliance")
        if action == "set":
            if not program:
                raise ValueError("program is required")
            if kwh is not None or duration_h is not None:
                model.set_manual(program, kwh, duration_h)
            if name is not None:
                model.set_name(program, name)
        elif action == "name":
            model.set_name(program or "", name)
            self.schedule_save()
            await self.async_request_refresh()
            return
        elif action == "delete":
            model.programs.pop(program or "", None)
        elif action == "reset":
            model.programs.clear()
        else:
            raise ValueError(f"Unknown action {action}")
        self.schedule_save()
        await self.async_run_planner()
        await self.async_request_refresh()

    def appliances_payload(self) -> list[dict]:
        out = []
        for eid in self.device_entries:
            if self.device_cfg(eid).get(CONF_DEVICE_TYPE) != DeviceType.APPLIANCE:
                continue
            m = self.appliances.get(eid)
            s_ = self.appliance_status(eid)
            out.append({"device_id": eid, "name": self.device_entries[eid].title,
                        "has_power_sensor": bool(self.device_cfg(eid).get(CONF_POWER_SENSOR)),
                        "can_start": self.appliance_control(eid) is not None, "energy_counter": "energy_total" in s_["roles"],
                        "state": s_["state"], "state_class": s_["state_class"], "program": s_["program"],
                        "program_name": s_["program_name"],
                        "roles": s_["roles"], **(m.summary() if m else {})})
        return out

    def mark_committed(self, eid: str) -> None:
        """A device was just set to Committed: open the commit grace period."""
        self._committed_at[eid] = dt_util.now()
        self._grace_cmds[eid] = 0

    def in_commit_grace(self, eid: str, now: datetime | None = None) -> bool:
        """First 30 min after commit (or after start-up) – and fewer than 3 commands sent since."""
        now = now or dt_util.now()
        since = self._committed_at.get(eid) or self._started_at
        return ((now - since).total_seconds() < COMMIT_GRACE_S
                and self._grace_cmds.get(eid, 0) < COMMIT_GRACE_COMMANDS)

    def command_interval_s(self, eid: str, now: datetime | None = None) -> float:
        """Minimum time between two commands to a device. Heaters regulated by an external
        room sensor (PI governor, typically heat pumps) get their own, longer interval to
        avoid wearing the compressor with frequent setpoint changes – except in the commit
        grace period, when a few corrections may follow at the normal interval."""
        d = self.device_cfg(eid) if eid in self.device_entries else {}
        last = self._last_switch_ts.get(eid)
        if self._user_change_ts is not None and last is not None and last < self._user_change_ts:
            return 0.0                    # first command after an occupancy / bedroom / mode change
        if d.get(CONF_DEVICE_TYPE) == DeviceType.CLIMATE_HEATING and d.get(CONF_ENABLE_PI_GOVERNOR):
            if self.in_commit_grace(eid, now):
                return self.control.min_interval_s
            return self.control.regulated_min_interval_s
        return self.control.min_interval_s

    def urgent_now(self) -> bool:
        """True when a command must go out at once: the hour allowance is about to be
        exceeded or a phase is beyond overload acceptance."""
        return bool(self.warning_active or self.limiters.oa.any_limiting()
                    or self.energy_projected_kwh > self.hour_allowance_kwh)

    async def _set_climate(self, now: datetime, eid: str, entity: str, temp: float, force: bool) -> None:
        st = self.hass.states.get(entity)
        attrs = st.attributes if st else {}
        cur = attrs.get("temperature")
        cur_f = float(cur) if cur is not None else None
        temp = climate_valid_temp(temp, attrs.get("min_temp"), attrs.get("max_temp"), attrs.get("target_temp_step"))
        if not should_send_command(cur_f, temp, self._last_switch_ts.get(eid), now,
                                   self.control.temp_min_delta_c, self.command_interval_s(eid, now),
                                   urgent=force, lower_is_relief=True):
            return
        grace = self.in_commit_grace(eid, now)
        # blocking: a rejected value (outside the device's range, wrong mode) is seen and reported
        if not await self._safe_call("climate", "set_temperature", {"entity_id": entity, "temperature": temp}, blocking=True):
            self._climate_error[eid] = f"{now:%H:%M} {temp:g} °C – {getattr(self, 'last_call_error', None) or 'service not available'}"
            self._last_switch_ts[eid] = now          # do not hammer the device; retry after the interval
            return
        self._climate_error.pop(eid, None)
        self._last_switch_ts[eid] = now
        self.commanded_setpoint[eid] = temp
        if grace:
            self._grace_cmds[eid] = self._grace_cmds.get(eid, 0) + 1

    async def _actuate_climate_heating(self, now, eid, d, entity, setback: bool) -> None:
        off = self.temp_offset.get(eid, 0.0)
        eco = (self._read_float(d.get(CONF_ECO_TEMP_ENTITY)) or 18.0) + off
        oot = self._read_float(d.get(CONF_OOT_TEMP_ENTITY)) or 10.0
        desired = self._planned_setpoint(eid)
        if desired is None:
            desired = oot if self.mode == GridMode.AWAY else (self._read_float(d.get(CONF_COMFORT_TEMP_ENTITY)) or 21.0) + off
        # never lower the room below comfort while the occupancy selector says we are in a
        # state this room needs comfort for (e.g. still home and awake after the scheduled bedtime)
        comfort_states = set(d.get(CONF_COMFORT_DURING) or ["home_awake", "home_office"])
        if self.room_type(eid) == ROOM_BEDROOM:
            comfort_states.discard(STATE_SLEEP)          # bedrooms are lowered while sleeping
        # Away and Arriving: nobody is home yet – the plan decides when the room gets warm (2.30.1: also
        # Arriving without an arrival time, which the plan treats as Away)
        home = self.mode == GridMode.HOME
        # 2.30.1: a room with its own schedule follows that, not the house's Occupancy. Only the bedroom's own
        # Sleeping / Awake selector goes before the schedule.
        scheduled = self.has_own_schedule(eid) and self.bedroom_state_or_none(eid) is None
        if home and not scheduled and self.room_state_now(eid) in comfort_states:
            comfort = self._read_float(d.get(CONF_COMFORT_TEMP_ENTITY))
            if comfort is not None:
                desired = max(desired, comfort + off)
        if (self.room_type(eid) == ROOM_BEDROOM and home and self.room_state_now(eid) == STATE_SLEEP
                and not (scheduled and self._comfort_at(eid, now))):
            desired = min(desired, eco)   # a sleeping bedroom is not heated above eco (2.14.5)
        # 2.23.0: an outdoor window/door open for a while -> eco until it is closed. The change goes
        # out at once both ways (command patience counts from the last command).
        hold = self.zone_window_hold(d.get(CONF_ZONE_ID) or "default_zone", now)
        if hold != self._window_hold_dev.get(eid, False):
            self._window_hold_dev[eid] = hold
            self._last_switch_ts.pop(eid, None)
            _LOGGER.info("%s: %s", self.device_entries[eid].title,
                         "window open – held at eco" if hold else "window closed – back to the plan")
        if hold:
            desired = min(desired, eco)
            setback = True                # no regulator correction while the window is open
        room = self._read_float(d.get(CONF_ROOM_TEMP_SENSOR))
        # 2.30.3: the card says why the regulator's last result is not used
        self._governor_pause[eid] = "window" if hold else "limit" if setback else "sensor" if room is None else None
        if setback:
            desired = min(desired, eco)   # capacity/phase protection still wins
        elif d.get(CONF_ENABLE_PI_GOVERNOR) and room is not None:
            desired = self.distributor.compute_heatpump_governor_setpoint(eid, desired, room, 10.0)
        await self._set_climate(now, eid, entity, desired, force=setback and self.warning_active)

    async def _actuate_hotwater(self, now, eid, d, entity, allowed: bool, setback: bool, safe: bool = False) -> None:
        if entity.startswith("switch."):
            # safe mode (no tank temperature) only switches ON – never faster than the relay guard
            await self._actuate_switch(now, eid, entity, allowed, min_interval_s=MIN_HOTWATER_RELAY_SECONDS,
                                       force=setback and self.warning_active and not allowed)
            return
        min_t = self._read_float(d.get(CONF_MIN_TEMP_ENTITY)) or 50.0
        desired = self._planned_setpoint(eid) or min_t
        if safe:
            desired = self._read_float(d.get(CONF_NOMINAL_TEMP_ENTITY)) or 65.0
        if setback:
            desired = min_t
        await self._set_climate(now, eid, entity, desired, force=setback and self.warning_active)

    def relay_foreign_change(self, eid: str, st: Any, now: datetime) -> None:
        """2.22.2: notice when something else (an automation, a thermostat helper, the device
        itself) switches a relay away from what Power Controller set. After RELAY_FOREIGN_MAX such
        changes within RELAY_FOREIGN_WINDOW_S Power Controller stops switching it for
        RELAY_BACKOFF_S – two controllers fighting over one relay wear it out."""
        cmd = self._relay_cmd.get(eid)
        changed = getattr(st, "last_changed", None)
        if cmd is None or st.state not in ("on", "off") or st.state == cmd[0] or changed is None:
            return
        if (changed - cmd[1]).total_seconds() <= 2:
            return
        self._relay_cmd[eid] = (st.state, changed)          # count each change once
        lst = [t for t in self._relay_foreign.get(eid, []) if (now - t).total_seconds() < RELAY_FOREIGN_WINDOW_S]
        lst.append(changed)
        self._relay_foreign[eid] = lst
        if len(lst) >= RELAY_FOREIGN_MAX and not self.relay_backed_off(eid, now):
            self._relay_backoff[eid] = now + timedelta(seconds=RELAY_BACKOFF_S)
            _LOGGER.warning("%s: switched back %d times within an hour by something other than Power Controller – "
                            "leaving it alone until %s", st.entity_id, len(lst), self._relay_backoff[eid])

    def relay_backed_off(self, eid: str, now: datetime) -> bool:
        until = self._relay_backoff.get(eid)
        return until is not None and now < until

    async def _actuate_switch(self, now, eid, entity, allowed: bool, min_interval_s: int = MIN_RELAY_SWITCH_SECONDS, force: bool = False) -> None:
        st = self.hass.states.get(entity)
        if st is None or st.state in ("unknown", "unavailable"):
            return
        self.relay_foreign_change(eid, st, now)
        if not force:
            if self.relay_backed_off(eid, now) or not self._can_switch(eid, now, min_interval_s):
                return
            # the minimum time counts from the relay's last change, whoever made it
            changed = getattr(st, "last_changed", None)
            if changed is not None and (now - changed).total_seconds() < min_interval_s:
                return
        domain = entity.split(".", 1)[0]
        if allowed and st.state == "off":
            if await self._safe_call(domain, "turn_on", {"entity_id": entity}):
                self._last_switch_ts[eid] = now
                self._relay_cmd[eid] = ("on", now)
        elif not allowed and st.state == "on":
            if await self._safe_call(domain, "turn_off", {"entity_id": entity}):
                self._last_switch_ts[eid] = now
                self._relay_cmd[eid] = ("off", now)

    async def _actuate_ev_charger(self, now, eid, d, phase_limits, budget_kw) -> None:
        alloc = self.allocations.get(eid)
        if alloc is None:
            return
        ev_kw = self.get_device_live_power_kw(eid)
        min_a = int((d.get(CONF_EV_MIN_CURRENT_A) or 6))
        max_a = int(self.ev_max_current_a(d))
        if alloc.allowed_kw <= 0.0:
            target_a = 0
        else:
            target_a = self.distributor.compute_ev_feedforward_amps(
                prev_target_a=self._last_ev_target_a.get(eid, min_a),
                ev_live_power_kw=ev_kw,
                ev_phase_pair=self.device_phase_pair(d),
                grid_phase_currents_a=self.phase_currents,
                phase_limits_a=phase_limits,
                tariff_limit_now_kw=budget_kw,
                # 2.24.0: averaged, so a heater cycling on/off does not start and stop the charge
                house_non_ev_kw=self.ev_house_avg_kw(eid, now, self.grid_power_kw - ev_kw),
                min_ev_a=min_a,
                # never above what the distributor granted (= plan share or lent capacity)
                max_ev_a=max(min_a, min(max_a, int(alloc.allowed_amps))),
                ramp=False,   # command patience limits how often the current changes
                # 2.24.0: after a pause only resume with some margin (else it pauses again at once)
                resume_margin_a=EV_RESUME_MARGIN_A if self._last_ev_target_a.get(eid) == 0 else 0,
                # 2.30.3: nothing is turned down while an overload is tolerated
                hold_a=int(self._last_ev_target_a.get(eid) or 0)
                if self.distributor.tolerates(phase_pair_conductors(self.device_phase_pair(d))) else 0,
            )
            if 0 < target_a < min_a:
                target_a = 0  # the charger cannot run below its minimum current

        charge_sw = d.get(CONF_EV_CHARGE_SWITCH)
        sw_state = self.hass.states.get(charge_sw) if charge_sw else None
        switch_on = bool(sw_state and sw_state.state == "on")
        active = self.ev_session_active(d)
        preheat = self.ev_preheating(eid)
        pnow = (self.priority_now.get(eid, False) and self.ev_charge_block(eid, d, now) is None) or preheat
        if target_a == 0:
            self._ev_start.pop(eid, None)
            # 2.23.0: safe mode counts as urgent too – the house must come down now
            urgent = self.urgent_now() or self.safe_mode_active
            may = self._can_switch(eid, now, MIN_EV_PAUSE_SECONDS) or urgent
            # pause (2.14.5, TxDefaultProfile since 2.23.0): more charging is planned for this plug-in ->
            # 0 A, Charge Control stays on – the OCPP session, its transaction id and its energy counter
            # continue (SuspendedEVSE). Only when no more charging is planned is the session ended.
            # 2.23.2: also while the car is still below its target – a plan without a slot right now
            # must not end the session (the Wallbox goes to Finishing and the charge is not resumed)
            # (only with a real state-of-charge reading; without one the plan alone decides)
            below_target = (self._read_float(d.get(CONF_EV_SOC_SENSOR)) is not None
                            and self.ev_energy_needed_kwh(eid, d) > 0.05)
            # 2.23.3: the target reached (real reading) is done, whatever is left in the plan
            # 2.28.0: the session is also kept (paused) for a cabin preheating that is running or planned
            more = self.ev_plugged_in(d) and (self.ev_preheat_ahead(eid, d, now) or (
                not self.ev_soc_target_reached(eid, d)
                and (self.planned_next_start(eid, now) is not None or below_target)))
            if active and more:
                if self._last_ev_target_a.get(eid) != 0 and may:
                    self._ev_pause_since.setdefault(eid, now)
                    if await self._send_ev_limit(eid, d, 0, now):
                        self._last_switch_ts[eid] = now
                        self.ev_event(eid, now, "pause", self._ev_zero_reason(eid, alloc, urgent))
                        nxt = self.planned_next_start(eid, now)
                        self._ev_last_action[eid] = f"pause {now:%H:%M} (0 A, Charge Control stays on" + (
                            f", next {nxt:%H:%M})" if nxt else ")")
                    elif urgent:
                        # the charger refused 0 A while the house must come down: end the session
                        await self._ev_force_stop(now, eid, d, "did not accept 0 A")
                        return
                if eid in self._ev_pause_since:
                    await self._ev_check_pause(now, eid, d, urgent)
                return
            # done (or no session to pause): 0 A first, then Charge Control off
            if (active or switch_on) and may:
                if self._last_ev_target_a.get(eid) != 0:
                    await self._send_ev_limit(eid, d, 0, now)
                if charge_sw and await self._safe_call("switch", "turn_off", {"entity_id": charge_sw}, blocking=True):
                    self._last_switch_ts[eid] = now
                    self.ev_event(eid, now, "stop", "target reached" if self.ev_soc_target_reached(eid, d)
                                  else self._ev_zero_reason(eid, alloc, urgent))
                    self._ev_last_action[eid] = f"stop {now:%H:%M}"
            self._ev_pause_since.pop(eid, None)
            self._last_ev_target_a[eid] = 0
            return
        self._ev_pause_since.pop(eid, None)

        if not active:
            if not charge_sw:
                self._ev_last_action[eid] = "no charge switch configured"
                return
            st = self._ev_start.get(eid)
            if st is None:
                # Priority now and the first start skip the restart pause
                if not (pnow or self._can_switch(eid, now, MIN_EV_PAUSE_SECONDS)):
                    self._ev_last_action[eid] = "waiting for restart pause"
                    return
                self.ev_event(eid, now, "start", f"{target_a} A" + (" (preheating)" if preheat else ""))
                await self._ev_begin_start(eid, d, target_a, now)
                return
            if (now - st["last_try"]).total_seconds() < EV_START_RETRY_S:
                self._ev_last_action[eid] = f"starting – waiting for the charger (try {st['tries']})"
                return
            if st["tries"] < EV_START_MAX_TRIES:
                await self._ev_switch_on(eid, d, now)
                return
            # the charger did not start: tell the user, wait the normal pause before trying again
            _LOGGER.warning("EV %s: Charge Control switched on %s times but no charging session started", eid, st["tries"])
            self._ev_start.pop(eid, None)
            self._ev_start_failed[eid] = now
            self._last_switch_ts[eid] = now
            self._ev_last_action[eid] = f"start failed {now:%H:%M}"
            return

        # charging session running (transaction / Charging / Suspended)
        just_started = self._ev_start.pop(eid, None) is not None
        if just_started:
            self._ev_start_failed.pop(eid, None)
            self._ev_last_action[eid] = f"charging since {now:%H:%M}"
        prev = self._last_ev_target_a.get(eid)
        last_cmd = self._last_ocpp_cmd_ts.get(eid)
        # no TxDefaultProfile sent yet (first cycle, or a TxProfile from before 2.23.0): send at once
        tx_new = self._last_ev_cmd_kind.get(eid) != "tx_default"
        # patient: only meaningful changes, at most every few minutes; reductions go out at
        # once only when the hour allowance or a phase is at risk (never increases)
        if just_started or tx_new or should_send_command(prev, target_a, last_cmd, now, self.control.ev_min_delta_a,
                                                         self.control.min_interval_s, urgent=self.urgent_now() or pnow,
                                                         lower_is_relief=True):
            if prev == 0 and target_a > 0 and not just_started:
                self.ev_event(eid, now, "resume", f"{target_a} A" + (" (preheating)" if preheat else ""))
            await self._send_ev_limit(eid, d, target_a, now)

    # ------------------------------------------------------------------ decision log (2.24.0)
    def _log_name(self, eid: str) -> str:
        entry = self.device_entries.get(eid)
        return entry.title if entry is not None else eid

    def _log_price_now(self, now: datetime) -> float | None:
        ps = self.price_series
        if ps is None or not ps.timestamps:
            return None
        if ps.total_price_15m:
            i = int((now - ps.timestamps[0]).total_seconds() // 900)
            return ps.total_price_15m[i] if 0 <= i < len(ps.total_price_15m) else None
        i = int((now - ps.timestamps[0]).total_seconds() // 3600)
        return ps.total_price_72h[i] if 0 <= i < len(ps.total_price_72h) else None

    def _log_device(self, now: datetime, eid: str) -> dict:
        """One device's line: what the plan wants now, what it was granted, what it does."""
        d = self.device_cfg(eid)
        dtype = d.get(CONF_DEVICE_TYPE)
        idx = self.slot_idx(now)
        al = self.allocations.get(eid)
        rec: dict[str, Any] = {
            "type": dtype, "com": bool(self.committed.get(eid)),
            "plan_kw": float(value_at(self.plans_15m.get(eid), idx) or 0.0),
            "grant_kw": al.allowed_kw if al else 0.0,
            "live_kw": self.get_device_live_power_kw(eid),
            "st": (al.status.value if hasattr(al.status, "value") else str(al.status)) if al else None,
            "why": al.reason if al else None,
        }
        raw = self.plan_slots
        if dtype == DeviceType.CLIMATE_HEATING:
            ctrl = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            rec.update(room_c=self._read_float(d.get(CONF_ROOM_TEMP_SENSOR)),
                       target_c=value_at(raw.targets.get(eid), idx) if raw else None,
                       pred_c=value_at(raw.predicted_temps.get(eid), idx) if raw else None,
                       plan_sp_c=value_at(raw.setpoints.get(eid), idx) if raw else None,
                       dev_sp_c=ctrl.attributes.get("temperature") if ctrl else None,
                       dev_c=ctrl.attributes.get("current_temperature") if ctrl else None,
                       action=ctrl.attributes.get("hvac_action") if ctrl else None,
                       mode=ctrl.state if ctrl else None,
                       comfort=self._comfort_at(eid, now))
        elif dtype == DeviceType.CLIMATE_HOTWATER:
            ctrl = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            rec.update(water_c=self._read_float(d.get(CONF_WATER_TEMP_SENSOR)),
                       plan_sp_c=value_at(raw.setpoints.get(eid), idx) if raw else None,
                       pred_c=value_at(raw.predicted_temps.get(eid), idx) if raw else None,
                       state=ctrl.state if ctrl else None)
        elif dtype == DeviceType.EV_CHARGER:
            rec.update(soc=self._read_float(d.get(CONF_EV_SOC_SENSOR)), target_soc=self.ev_target_soc(eid),
                       need_kwh=self.ev_energy_needed_kwh(eid, d), conn=self.ev_status(d)[0],
                       cmd_a=self._last_ev_target_a.get(eid), offered_a=self._read_float(d.get(CONF_EV_OFFERED_SENSOR)),
                       meas_a=self._read_float(d.get(CONF_EV_CURRENT_SENSOR)), limit=self.distributor.last_ev_limit,
                       finishing=self.ev_finishing(eid, d), preheat=self.ev_preheating(eid) or None,
                       block=self.ev_charge_block(eid, d, now), last=self._ev_last_action.get(eid))
        elif dtype == DeviceType.APPLIANCE and rec["com"]:
            hold = self.appliances[eid].hold if eid in self.appliances else None
            rec.update(plan_kw=self._appl_rate.get(eid, rec["plan_kw"]), held=hold["state"] if hold else None,
                       held_why=hold["why"] if hold else None)
        elif dtype == DeviceType.SWITCH:
            st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            rec.update(state=st.state if st else None, runtime_h=self._day_runtime_h.get(eid, 0.0))
        elif dtype == DeviceType.PIPE_HEATING:
            st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            rec.update(state=st.state if st else None, runtime_h=self._day_runtime_h.get(eid, 0.0),
                       pipe_c=self.pipe_temp(d), want=self._pipe_want.get(eid), held=self._pipe_held.get(eid),
                       switches_h=pipe_heating.switches_within(self._pipe_switch_ts.get(eid, []), now, 3600),
                       limiter_h=pipe_heating.switches_within(self._pipe_limiter_ts.get(eid, []), now, 3600),
                       cut=eid in self._pipe_cut or None,
                       owed_h=round(self._pipe_owed.get(eid, 0.0), 2))
        return {k: v for k, v in rec.items() if v is not None}

    def _log_cycle(self, now: datetime, budget_kw: float) -> None:
        if not self.decision_log.enabled:
            return
        try:
            self.decision_log.sample(now, {
                "price": self._log_price_now(now), "allow": self.hour_allowance_kwh,
                "e_hour": self.energy_this_hour_kwh, "proj": self.energy_projected_kwh,
                "grid_kw": self.grid_power_kw, "budget_kw": budget_kw, "unc_kw": self.uncontrolled_kw,
                "out_c": self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR)),
                "mode": str(self.mode.value if hasattr(self.mode, "value") else self.mode),
                "safe": bool(self.safe_mode_active), "warn": bool(self.warning_active),
                "ph": {f"{k}_a": float(v) for k, v in self.phase_currents.items()},
                "dev": {self._log_name(eid): self._log_device(now, eid) for eid in self.device_entries},
            })
        except Exception:  # noqa: BLE001 – the log must never disturb the control
            _LOGGER.debug("Decision log: sample failed", exc_info=True)
            return
        minute = now.strftime("%H:%M")
        if minute != self._log_flush_min:
            self._log_flush_min = minute
            lines = self.decision_log.take_lines()
            self.hass.async_add_executor_job(self.decision_log.write, lines, now.date())

    def _log_plan(self, now: datetime, caps: list, prices: list, outdoor: list) -> None:
        """Snapshot of a new plan: per device the next 24 h, and the inputs it was made with."""
        if not self.decision_log.enabled:
            return
        raw = self.plan_slots
        spp = self.plan_spp or 1
        n = 24 * spp
        devs = {}
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            dtype = d.get(CONF_DEVICE_TYPE)
            rec: dict[str, Any] = {"type": dtype, "com": bool(self.committed.get(eid)),
                                   "kw": [round(float(x or 0.0), 2) for x in (self.plans_15m.get(eid) or [])[:n]],
                                   "unmet": raw.unmet.get(eid) if raw else None}
            if dtype == DeviceType.CLIMATE_HEATING and raw:
                zid = d.get(CONF_ZONE_ID) or "default_zone"
                rec.update(target_c=[round(float(x), 1) for x in (raw.targets.get(eid) or [])[:n]],
                           pred_c=[round(float(x), 2) for x in (raw.predicted_temps.get(eid) or [])[:n]],
                           sp_c=[round(float(x), 1) for x in (raw.setpoints.get(eid) or [])[:n]],
                           zone_unmet=raw.unmet.get(f"zone:{zid}"),
                           room_c=self._read_float(d.get(CONF_ROOM_TEMP_SENSOR)))
                zone = self.zones.get(zid)
                if zone is not None:   # 2.24.1: the model the plan used, to compare with the reality
                    a, b = zone.plan_params
                    rec.update(alpha=round(float(a), 4), beta=round(float(b), 4), zone=zid)
            elif dtype == DeviceType.EV_CHARGER:
                rec.update(soc=self._read_float(d.get(CONF_EV_SOC_SENSOR)), need_kwh=self.ev_energy_needed_kwh(eid, d),
                           charging=self.ev_is_charging(eid, d), min_unmet=raw.ev_min_unmet.get(eid) if raw else None)
            devs[self._log_name(eid)] = {k: v for k, v in rec.items() if v is not None}
        self.decision_log.plan(now, {
            "start": self.plan_start.isoformat() if self.plan_start else None, "spp": spp,
            "solver": raw.solver if raw else None, "ms": raw.solve_ms if raw else None,
            "caps": [round(float(x), 3) for x in (caps or [])[:24]],
            "base": [round(float(x), 3) for x in (self.plan_baseload_72h or [])[:24]],
            "price": [round(float(x), 4) for x in (prices or [])[:n]],
            "out_c": [round(float(x), 1) for x in (outdoor or [])[:24]],
            "profile": str(getattr(self.priority_profile, "value", self.priority_profile)),
            "settings": self.control.to_dict(),
            "dev": devs,
        })

    def _ev_zero_reason(self, eid: str, alloc, urgent: bool) -> str:
        """2.24.0: why the EV gets 0 A right now (for the event list)."""
        if self.safe_mode_active:
            return "safe mode"
        if alloc is None or alloc.allowed_kw <= 0.0:
            block = self.ev_charge_block(eid, self.device_cfg(eid), dt_util.now())
            if block and not self.ev_preheating(eid):
                return block
            reason = getattr(alloc, "reason", None) if alloc is not None else None
            return {"blocked": "planned, but no room in the hour allowance / phases",
                    "not planned": "no charging planned now"}.get(reason or "", "no charging planned now")
        lim = self.distributor.last_ev_limit
        return {"phase": "phase current limit", "allowance": "hour allowance used by the rest of the house"}.get(
            lim, "below the minimum current") + (" (urgent)" if urgent else "")

    async def _ev_begin_start(self, eid: str, d: dict, target_a: int, now: datetime) -> None:
        """Start a charging session: availability on, then Charge Control on (RemoteStartTransaction).
        2.23.0: the current (TxDefaultProfile) is sent first, so the session starts at the planned
        current – a 0 A left from a pause would otherwise start it suspended. Never limit_amps
        (= the charger's Maximum Current)."""
        avail = d.get(CONF_EV_AVAILABILITY_SWITCH)
        av_state = self.hass.states.get(avail) if avail else None
        if av_state is not None and av_state.state == "off":
            await self._safe_call("switch", "turn_on", {"entity_id": avail}, blocking=True)
        self._last_ev_cmd_kind.pop(eid, None)
        # a charger may refuse a current before the session exists: no alarm then – it is sent
        # again as soon as the session runs
        await self._send_ev_limit(eid, d, target_a, now, quiet=True)
        self._last_ev_cmd_kind.pop(eid, None)
        self._ev_start[eid] = {"since": now, "last_try": now, "tries": 0}
        await self._ev_switch_on(eid, d, now)

    async def _ev_switch_on(self, eid: str, d: dict, now: datetime) -> None:
        st = self._ev_start.setdefault(eid, {"since": now, "last_try": now, "tries": 0})
        st["tries"] += 1
        st["last_try"] = now
        ok = await self._safe_call("switch", "turn_on", {"entity_id": d.get(CONF_EV_CHARGE_SWITCH)}, blocking=True)
        self._last_switch_ts[eid] = now
        self._ev_last_action[eid] = (f"Charge Control on {now:%H:%M} (try {st['tries']})" if ok
                                     else f"Charge Control could not be switched on {now:%H:%M}")

    def ev_session_active(self, d: dict) -> bool:
        """A charging session exists: a transaction id, or the connector reports Charging /
        SuspendedEV / SuspendedEVSE / Finishing. Without those sensors the Charge Control switch
        decides (in the OCPP integration it is on while a session runs).

        Charge Control OFF overrides a transaction id or a Suspended status: the OCPP integration
        keeps the last transaction id (and some chargers keep reporting SuspendedEVSE) after a
        session has ended, which made PC send currents to a session that did not exist instead of
        switching Charge Control on. Only energy actually flowing (status Charging) counts then."""
        raw, _ = self.ev_status(d)
        norm = raw.replace(" ", "").replace("_", "").lower() if raw is not None else None
        sw = d.get(CONF_EV_CHARGE_SWITCH)
        sw_st = self.hass.states.get(sw) if sw else None
        if sw_st is not None and sw_st.state == "off":
            return norm == "charging"
        if self.ev_transaction_id(d) is not None:
            return True
        if norm is not None:
            return norm in ("charging", "suspendedev", "suspendedevse", "finishing")
        return bool(sw_st and sw_st.state == "on")

    # ------------------------------------------------------------------ EV status helpers
    def ev_status(self, d: dict) -> tuple[str | None, str | None]:
        """(raw OCPP connector status, readable text) or (None, None) without a status sensor."""
        ent = d.get(CONF_EV_STATUS_SENSOR)
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in ("unknown", "unavailable", ""):
            return None, None
        raw = str(st.state)
        info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower())
        return raw, (info[0] if info else raw.replace("_", " ").capitalize())

    def ev_soc_target_reached(self, eid: str, d: dict) -> bool:
        """A real state-of-charge reading at or above the target."""
        return (self._read_float(d.get(CONF_EV_SOC_SENSOR)) is not None
                and self.ev_energy_needed_kwh(eid, d) <= 0.05)

    def ev_finishing(self, eid: str, d: dict) -> bool:
        """2.23.3: a charge that is running and has little left goes on to the target.

        The plan's energy is an estimate – a cold battery takes energy to warm up before the level
        rises. A block of exactly the missing 0.75 kWh ended after 15 min at 79 % of 80 %, and each
        later try started cold again. While the car charges, is below its target (state-of-charge
        reading) and needs at most EV_FINISH_H at the charger's power, it counts as planned; the
        hour allowance, fuse and phases still limit it."""
        if not self.committed.get(eid, False) or self._read_float(d.get(CONF_EV_SOC_SENSOR)) is None:
            return False
        if not self.ev_is_charging(eid, d):
            # the car may pause by itself for a moment (SuspendedEV, e.g. warming the battery): while
            # Power Controller still offers current that is no reason to pause – for up to
            # EV_FINISH_CAR_PAUSE_S, after that the car is taken at its word
            raw, _ = self.ev_status(d)
            by_car = bool(raw) and raw.replace(" ", "").replace("_", "").lower() == "suspendedev"
            if not (by_car and self._last_ev_target_a.get(eid, 0) > 0):
                self._ev_car_pause_since.pop(eid, None)
                return False
            since = self._ev_car_pause_since.setdefault(eid, dt_util.now())
            if (dt_util.now() - since).total_seconds() > EV_FINISH_CAR_PAUSE_S:
                return False
        else:
            self._ev_car_pause_since.pop(eid, None)
        need = self.ev_energy_needed_kwh(eid, d)
        return 0.05 < need <= self.device_nominal_kw(d) * EV_FINISH_H

    def ev_battery_cool_h(self, eid: str, now: datetime | None = None) -> float | None:
        """2.24.0: hours since the battery was last warm (plug-in or charging); None = unknown."""
        ts = self._ev_warm_ts.get(eid) or self.ev_session_start.get(eid)
        if ts is None:
            return None
        return max(0.0, ((now or dt_util.now()) - ts).total_seconds() / 3600.0)

    def ev_opt_range_kw(self, d: dict) -> tuple[float, float]:
        """2.24.0: the optimal charging current range in kW (230 V pair), within the charger's limits."""
        min_a = float(d.get(CONF_EV_MIN_CURRENT_A) or 6)
        max_a = self.ev_max_current_a(d)
        lo = min(max_a, max(min_a, float(self.control.ev_opt_min_a)))
        hi = min(max_a, max(lo, float(self.control.ev_opt_max_a)))
        return lo * 230.0 / 1000.0, hi * 230.0 / 1000.0

    def ev_house_avg_kw(self, eid: str, now: datetime, house_kw: float) -> float:
        """2.24.0: the house load without the EV, averaged over the last minutes (shorter near the end
        of the hour). A heat pump or oven switching on for a moment no longer pauses the charge."""
        left_s = 3600.0 - (now.minute * 60 + now.second)
        window = max(30.0, min(float(EV_HOUSE_AVG_S), left_s / 2.0))
        hist = [x for x in self._ev_house_hist.get(eid, []) if (now - x[0]).total_seconds() <= EV_HOUSE_AVG_S]
        hist.append((now, max(0.0, float(house_kw))))
        self._ev_house_hist[eid] = hist
        vals = [v for ts, v in hist if (now - ts).total_seconds() <= window]
        return sum(vals) / len(vals) if vals else max(0.0, float(house_kw))

    def ev_event(self, eid: str, now: datetime, kind: str, reason: str) -> None:
        """2.24.0: keep the last starts / pauses / resumes / stops with their reason (card, diagnostics)."""
        lst = self._ev_events.setdefault(eid, [])
        lst.append({"ts": now.isoformat(), "kind": kind, "reason": reason})
        del lst[:-30]
        self.decision_log.event(now, {"dev": self._log_name(eid), "kind": f"ev_{kind}", "reason": reason,
                                      "soc": self._read_float(self.device_cfg(eid).get(CONF_EV_SOC_SENSOR)),
                                      "grid_kw": round(self.grid_power_kw, 3),
                                      "e_hour": round(self.energy_this_hour_kwh, 3),
                                      "allow": self.hour_allowance_kwh})
        _LOGGER.info("EV %s: %s (%s)", eid, kind, reason)

    def ev_planned_kw_now(self, eid: str, d: dict, planned_kw: float) -> float:
        """The EV's power for the distributor: 0 when the target is reached or the car does not take
        charging now, the charger's power while a charge finishes (see ev_finishing), else the plan
        (``planned_kw``, without preheating). 2.28.0: plus the power of a running preheating."""
        blocked = self.ev_soc_target_reached(eid, d) or self.ev_charge_block(eid, d, dt_util.now()) is not None
        if self.ev_preheating(eid):
            kw = self.ev_preheat_kw(eid, d) + ev_car.OFFER_MARGIN_KW
            if blocked:       # all the measured power is preheating: always offer a little more than it takes
                return min(self.device_nominal_kw(d), max(kw, self.get_device_live_power_kw(eid) + 0.7))
            return min(self.device_nominal_kw(d), kw + planned_kw)
        if blocked:
            return 0.0
        if planned_kw < 0.05 and self.ev_finishing(eid, d):
            return self.device_nominal_kw(d)
        return planned_kw

    # ------------------------------------------------------------------ the car's own data (2.28.0)
    def ev_home(self, d: dict) -> bool | None:
        """Is the car at home? None = no location (not configured / unavailable): the plug decides."""
        ent = d.get(CONF_EV_LOCATION)
        st = self.hass.states.get(ent) if ent else None
        if st is None or str(st.state).lower() in ("unknown", "unavailable", "none", ""):
            return None
        return str(st.state).lower() == "home"

    def ev_timer_window(self, eid: str, d: dict) -> tuple[int, int] | None:
        """(start, stop) of the car's own charge timer in minutes after midnight; None = no limit. While the
        car's data is unavailable the last known window counts."""
        if not (d.get(CONF_EV_TIMER_SWITCH) and d.get(CONF_EV_TIMER_START) and d.get(CONF_EV_TIMER_STOP)):
            return None
        sw = self.hass.states.get(d[CONF_EV_TIMER_SWITCH])
        if sw is not None and sw.state == "off":
            self._ev_timer_last[eid] = None
        elif sw is not None and sw.state == "on":
            a, b = (ev_car.parse_hhmm(st.state) if (st := self.hass.states.get(d[k])) else None
                    for k in (CONF_EV_TIMER_START, CONF_EV_TIMER_STOP))
            if a is not None and b is not None:
                self._ev_timer_last[eid] = (a, b) if a != b else None
        return self._ev_timer_last.get(eid)

    def ev_charge_block(self, eid: str, d: dict, now: datetime) -> str | None:
        """Why the car must not / does not charge now (preheating is not affected by the timer)."""
        if self.ev_home(d) is False:
            return "the car is not at home"
        win = self.ev_timer_window(eid, d)
        t = dt_util.as_local(now)
        if not ev_car.in_window(t.hour * 60 + t.minute, win):
            return f"outside the car's own charge timer ({ev_car.window_text(win)})"
        return None

    def ev_car_temp(self, d: dict) -> float | None:
        """The car's outdoor temperature – only at home, and not an old reading."""
        return self._read_float(d.get(CONF_EV_OUTDOOR_SENSOR), max_age_s=int(ev_car.CAR_TEMP_MAX_AGE_S)) \
            if self.ev_home(d) is not False else None

    def ev_outdoor_72h(self, d: dict) -> list[float]:
        base = list(self._plan_outdoor or [])
        if not base:
            t = self._read_float(self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR))
            base = [t if t is not None else 5.0] * PLANNING_HORIZON_HOURS
        return ev_car.blend_outdoor(base, self.ev_car_temp(d))

    def ev_preheat_kw(self, eid: str, d: dict, temp_c: float | None = None) -> float:
        t = temp_c if temp_c is not None else self.ev_outdoor_72h(d)[0]
        return ev_car.preheat_kw(t, float(self.control.ev_preheat_mild_kw), float(self.control.ev_preheat_cold_kw),
                                 self.ev_preheat_learned.get(eid))

    def ev_preheating(self, eid: str) -> bool:
        return eid in self._ev_preheat_since

    def ev_preheat_until(self, eid: str, d: dict, now: datetime) -> datetime | None:
        """End of the running preheating: the car's remaining time, else the calendar, else 30 minutes."""
        since = self._ev_preheat_since.get(eid)
        if since is None:
            return None
        left = self._read_float(d.get(CONF_EV_CLIMATE_LEFT))
        if left is not None and 0 < left <= ev_car.PREHEAT_MAX_S / 60.0:
            return now + timedelta(minutes=left)
        nxt = next((r for r in self.ev_ready_times.get(eid, []) if r > now), None)
        if nxt is not None and nxt - now <= timedelta(minutes=ev_car.PREHEAT_MIN):
            return nxt
        return max(since + timedelta(minutes=ev_car.PREHEAT_MIN), now + timedelta(minutes=1))

    def ev_preheat_ahead(self, eid: str, d: dict, now: datetime) -> bool:
        """A preheating is running or planned within the plan's horizon, and the car is here."""
        if self.ev_home(d) is False:
            return False
        return self.ev_preheating(eid) or any(
            now < r <= now + timedelta(hours=PLANNING_HORIZON_HOURS) for r in self.ev_ready_times.get(eid, []))

    def _ev_car_signature(self, eid: str, d: dict, now: datetime) -> tuple:
        return (self.ev_home(d) is not False, self.ev_timer_window(eid, d), self.ev_preheating(eid),
                tuple(r for r in self.ev_ready_times.get(eid, []) if r > now))

    def _ev_car_spec(self, eid: str, d: dict) -> dict[str, Any]:
        """Planner input: when the car accepts charging, its preheating and its outdoor temperature."""
        now = dt_util.now()
        start = self.occ_start or now.replace(minute=0, second=0, microsecond=0)
        n = PLANNING_HORIZON_HOURS * 4
        temps = self.ev_outdoor_72h(d)
        spans = ev_car.preheat_intervals(self.ev_ready_times.get(eid, []), self.ev_preheat_until(eid, d, now), now)
        win = self.ev_timer_window(eid, d)
        self._ev_plan_sig[eid] = self._ev_car_signature(eid, d, now)
        return {"charge_mask_15m": ev_car.window_mask(start, n, win, dt_util.as_local) if win else None,
                "preheat_15m": ev_car.preheat_profile(
                    spans, start, n, lambda h: self.ev_preheat_kw(eid, d, temps[min(h, len(temps) - 1)])) if spans else None,
                "outdoor_temps_72h": temps}

    def _ev_detect_preheat(self, eid: str, d: dict, now: datetime) -> bool:
        if not self.ev_plugged_in(d) or self.ev_home(d) is False:
            return False
        req = self.hass.states.get(d.get(CONF_EV_CLIMATE_REQUEST) or "")
        req_s = None if req is None or req.state in ("unknown", "unavailable", "") else str(req.state)
        on = self._state_on(d.get(CONF_EV_CLIMATE_ENTITY)) if d.get(CONF_EV_CLIMATE_ENTITY) else None
        if not d.get(CONF_EV_CLIMATE_ENTITY) and req_s is not None:
            on = True                                   # only the request type is configured: it decides
        told = ev_car.is_preheating(on, req_s)
        if told:
            return True
        for r in self.ev_ready_times.get(eid, []):
            begin = r - timedelta(minutes=ev_car.PREHEAT_MIN)
            if begin <= now < r:
                return told is None or (now - begin).total_seconds() < ev_car.PREHEAT_CONFIRM_S
        return False

    def _update_ev_cars(self, now: datetime, dt_s: float) -> None:
        """Preheating calendar, running preheating (with its measured power), and a new plan when the
        car's data changed."""
        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.EV_CHARGER:
                continue
            cal, last = d.get(CONF_EV_PREHEAT_CALENDAR), self._ev_cal_ts.get(eid)
            if not cal:
                self.ev_ready_times.pop(eid, None)
            elif last is None or (now - last).total_seconds() >= booking.FETCH_INTERVAL_S:
                self._ev_cal_ts[eid] = now
                self.hass.async_create_task(self._async_read_preheat_calendar(eid, cal, now))
            active = self._ev_detect_preheat(eid, d, now)
            since = self._ev_preheat_since.get(eid)
            old = self._ev_preheat_acc.get(eid)
            if active and since is None and old != [-1.0, 0.0]:
                self._ev_preheat_since[eid] = now
                self._ev_preheat_acc[eid] = [0.0, 0.0]
            elif active and since is not None and (now - since).total_seconds() > ev_car.PREHEAT_MAX_S:
                self._ev_preheat_since.pop(eid)          # an old value from the car: ignored until it changes
                self._ev_preheat_acc[eid] = [-1.0, 0.0]
            elif active and since is not None:
                self._ev_measure_preheat(eid, d, now, dt_s)
            elif not active:
                self._ev_preheat_since.pop(eid, None)
                kwh, secs = self._ev_preheat_acc.pop(eid, None) or (0.0, 0.0)
                if secs >= ev_car.LEARN_MIN_S:
                    self.ev_preheat_learned[eid] = (self.ev_preheat_learned.get(eid, []) + [
                        [round(self.ev_outdoor_72h(d)[0], 1), round(kwh * 3600.0 / secs, 2)]])[-ev_car.LEARN_KEEP:]
                    self.schedule_save()
            sig = self._ev_car_signature(eid, d, now)
            plan = self._ev_plan_sig.get(eid)
            if plan is not None:
                plan = (*plan[:3], tuple(r for r in plan[3] if r > now))      # a ready time that has passed is no change
                self._ev_plan_sig[eid] = sig
                if plan != sig:
                    self.hass.async_create_task(self.async_run_planner())

    def _ev_measure_preheat(self, eid: str, d: dict, now: datetime, dt_s: float) -> None:
        """Learn the preheating power – only while nothing else (charging) and no low current hides it."""
        kw = self._read_float(d.get(CONF_POWER_SENSOR))
        if kw is None or kw < 0.3 or not (self.ev_soc_target_reached(eid, d) or self.ev_charge_block(eid, d, now)):
            return
        cmd = self._last_ev_target_a.get(eid) if self.committed.get(eid) else None
        if cmd is not None and kw > cmd * 0.23 - 0.3:
            return
        acc = self._ev_preheat_acc.setdefault(eid, [0.0, 0.0])
        acc[0] += kw * dt_s / 3600.0
        acc[1] += dt_s

    async def _async_read_preheat_calendar(self, eid: str, cal: str, now: datetime) -> None:
        resp = await self._call_with_response("calendar", "get_events", {
            "entity_id": cal, "start_date_time": now.isoformat(),
            "end_date_time": (now + timedelta(hours=PLANNING_HORIZON_HOURS + 1)).isoformat()})
        if resp is None:
            return                                       # keep what was read last
        self.ev_ready_times[eid] = [
            t for t in (dt_util.as_local(x) for x in ev_car.ready_times((resp.get(cal) or {}).get("events") or [],
                                                                       dt_util.parse_datetime)) if t > now]

    def ev_car_attributes(self, eid: str, d: dict, now: datetime) -> dict[str, Any]:
        win = self.ev_timer_window(eid, d)
        until = self.ev_preheat_until(eid, d, now)
        ready = next((r for r in self.ev_ready_times.get(eid, []) if r > now), None)
        uses = any(d.get(k) for k in (CONF_EV_PREHEAT_CALENDAR, CONF_EV_CLIMATE_ENTITY, CONF_EV_CLIMATE_REQUEST))
        return {"car_home": self.ev_home(d), "car_timer": ev_car.window_text(win) or None,
                "charge_block": self.ev_charge_block(eid, d, now), "car_outdoor_c": self.ev_car_temp(d),
                "preheating": self.ev_preheating(eid), "preheat_until": until.isoformat() if until else None,
                "preheat_ready": ready.isoformat() if ready else None,
                "preheat_kw": self.ev_preheat_kw(eid, d) if uses else None,
                "preheat_learned": len(self.ev_preheat_learned.get(eid, []))}

    def ev_energy_needed_kwh(self, eid: str, d: dict) -> float:
        """Energy up to the target state of charge (50 % assumed without a reading), as the planner sees it."""
        soc = self._read_float(d.get(CONF_EV_SOC_SENSOR))
        cap_kwh = float(d.get(CONF_EV_BATTERY_KWH) or 75.0)
        return max(0.0, (self.ev_target_soc(eid) - (soc if soc is not None else 50.0)) / 100.0 * cap_kwh)

    def ev_plugged_in(self, d: dict) -> bool:
        raw, _ = self.ev_status(d)
        if raw is not None:
            info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower())
            if info is not None:
                return info[2]
        return bool(self._state_on(d.get(CONF_EV_CONNECTED_SENSOR)))

    def ev_is_charging(self, eid: str, d: dict) -> bool:
        """Connector status decides when configured (Charging = energy flows); otherwise the
        measured power (> 0.5 kW)."""
        raw, _ = self.ev_status(d)
        if raw is not None:
            info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower())
            if info is not None:
                return info[1]
        return self.get_device_live_power_kw(eid) > 0.5

    def ev_max_current_a(self, d: dict) -> float:
        """Charger rating, further limited by the car's own current limiter when configured."""
        a = float(d.get(CONF_NOMINAL_CURRENT_A) or 32)
        car = self._read_float(d.get(CONF_EV_CAR_LIMIT_ENTITY))
        if car is not None and car > 0:
            a = min(a, car)
        return a

    def device_nominal_kw(self, d: dict) -> float:
        """Nominal power; for an EV limited by the car's current limiter (230 V IT pair)."""
        p = float(d.get(CONF_NOMINAL_POWER_KW) or 1.0)
        if d.get(CONF_DEVICE_TYPE) == DeviceType.EV_CHARGER and d.get(CONF_EV_CAR_LIMIT_ENTITY):
            p = min(p, self.ev_max_current_a(d) * 230.0 / 1000.0)
        return p

    def ev_transaction_id(self, d: dict, eid: str | None = None) -> int | None:
        """Transaction id from the OCPP sensor. With ``eid`` (2.15.0): the last valid id of this
        plug-in is remembered (also across HA restarts) and used while the sensor shows 0 but the
        session clearly runs – Charge Control on and the connector Charging / Suspended. Older OCPP
        integration versions lose the id on a restart or reconnect while the charger keeps charging."""
        ent = d.get(CONF_EV_TRANSACTION_SENSOR)
        st = self.hass.states.get(ent) if ent else None
        tid = parse_transaction_id(st.state if st else None)
        if eid is None:
            return tid
        if tid is not None:
            if self.ev_tx_cache.get(eid) != tid:
                _LOGGER.info("EV %s: transaction id %s (was %s)", eid, tid, self.ev_tx_cache.get(eid))
                self.ev_tx_cache[eid] = tid
                self.schedule_save()
            return tid
        cached = self.ev_tx_cache.get(eid)
        if cached is None:
            return None
        raw, _ = self.ev_status(d)
        norm = raw.replace(" ", "").replace("_", "").lower() if raw else None
        sw = d.get(CONF_EV_CHARGE_SWITCH)
        sw_st = self.hass.states.get(sw) if sw else None
        running = (norm in ("charging", "suspendedev", "suspendedevse")
                   and (sw_st is None or sw_st.state == "on") and self.ev_plugged_in(d))
        if running:
            return cached
        if norm in ("available", "finishing", "unavailable", "faulted") or not self.ev_plugged_in(d):
            _LOGGER.info("EV %s: session ended – forgetting transaction id %s", eid, cached)
            self.ev_tx_cache.pop(eid, None)
            self.schedule_save()
        return None

    async def _send_ev_limit(self, eid: str, d: dict, limit_a: int, now: datetime, quiet: bool = False) -> bool:
        """ocpp.set_charge_rate with a TxDefaultProfile (2.23.0) – pauses at 0 A without ending the
        session, and needs no transaction id."""
        data = ocpp_charge_rate_data(limit_a, int(d.get(CONF_EV_CONN_ID) or 1))
        ok = await self._safe_call("ocpp", "set_charge_rate", data, blocking=True,
                                   text=f"set charging current {int(limit_a)} A" if limit_a else "paused charging (0 A)",
                                   log_entity=d.get(CONF_EV_CHARGE_SWITCH) or d.get(CONF_TARGET_ENTITY))
        if ok:
            self._last_ev_target_a[eid] = int(limit_a)
            self._last_ocpp_cmd_ts[eid] = now
            self._last_ev_cmd_kind[eid] = "tx_default"
        elif quiet:
            _LOGGER.info("EV %s: set_charge_rate %s A before the session was not accepted", eid, limit_a)
        else:
            _LOGGER.warning("EV %s: set_charge_rate %s A was not accepted (data: %s)", eid, limit_a, data)
            self._ocpp_rejected[eid] = now
        return ok

    def _ev_still_charging(self, eid: str, d: dict) -> bool:
        """0 A was sent but the car still draws power (measured power, else current, else status).

        2.23.2: power and current count only when reported after the pause began. A suspended
        Wallbox stops sending meter values, so its power sensor kept the last reading of the
        ramp-down (e.g. 1.4 kW) – that looked like "still charging" and ended the session."""
        raw, _ = self.ev_status(d)
        info = EV_STATUS_TEXT.get(raw.replace(" ", "").replace("_", "").lower()) if raw else None
        since = self._ev_pause_since.get(eid)

        def fresh(ent: str | None) -> float | None:
            st = self.hass.states.get(ent) if ent else None
            if st is None:
                return None
            if since is not None and self._last_seen(st) < since + timedelta(seconds=EV_PAUSE_FRESH_S):
                return None
            return self._read_float(ent)

        return ev_pause_ignored(0, fresh(d.get(CONF_POWER_SENSOR)),
                                fresh(d.get(CONF_EV_CURRENT_SENSOR)), info[1] if info else None)

    async def _ev_check_pause(self, now: datetime, eid: str, d: dict, urgent: bool) -> None:
        """2.23.0: a pause the charger does not follow. When the car still charges EV_PAUSE_VERIFY_S
        after 0 A (EV_PAUSE_VERIFY_URGENT_S in safe mode or when the hour / a phase is at risk), or
        the charger refuses 0 A while it is urgent, Charge Control is switched off. That ends the
        session – the last resort; a pause the charger follows keeps it."""
        since = self._ev_pause_since.get(eid)
        if since is None:
            return
        if not self._ev_still_charging(eid, d):
            return
        wait = EV_PAUSE_VERIFY_URGENT_S if urgent else EV_PAUSE_VERIFY_S
        if (now - since).total_seconds() < wait:
            return
        await self._ev_force_stop(now, eid, d, "kept charging at 0 A")

    async def _ev_force_stop(self, now: datetime, eid: str, d: dict, why: str) -> None:
        charge_sw = d.get(CONF_EV_CHARGE_SWITCH)
        if not charge_sw:
            self._ev_last_action[eid] = f"charger {why} – no Charge Control switch to stop it"
            return
        sw = self.hass.states.get(charge_sw)
        if sw is not None and sw.state == "off":
            return
        _LOGGER.warning("EV %s: the charger %s – switching Charge Control off", eid, why)
        if await self._safe_call("switch", "turn_off", {"entity_id": charge_sw}, blocking=True):
            self._last_switch_ts[eid] = now
            self._ev_pause_failed[eid] = (now, why)
            self._ev_pause_since.pop(eid, None)
            self._last_ev_target_a[eid] = 0
            self._ev_last_action[eid] = f"Charge Control off {now:%H:%M} – the charger {why}"

    # ------------------------------------------------------------------ manual control (2.23.0)
    def ev_manual_current(self, eid: str) -> int:
        d = self.device_cfg(eid)
        return int(self.ev_manual_a.get(eid) or self.ev_max_current_a(d))

    async def async_ev_manual(self, eid: str, action: str, current_a: float | None = None) -> None:
        """Start / stop / pause / resume an uncommitted EV charger, or set the current offered.
        Pause and the current use the same TxDefaultProfile as Power Controller does (the session
        continues); stop switches Charge Control off (the session ends)."""
        if eid not in self.device_entries or self.device_cfg(eid).get(CONF_DEVICE_TYPE) != DeviceType.EV_CHARGER:
            raise ValueError("Not a Power Controller EV charger")
        if self.committed.get(eid):
            raise ValueError("The charger is committed – Power Controller controls it. Set it to Uncommitted first.")
        d = self.device_cfg(eid)
        now = dt_util.now()
        min_a = int(d.get(CONF_EV_MIN_CURRENT_A) or 6)
        max_a = int(self.ev_max_current_a(d))
        charge_sw = d.get(CONF_EV_CHARGE_SWITCH)
        if action == "set_current":
            if current_a is None:
                raise ValueError("current_a is needed")
            amps = int(round(float(current_a)))
            amps = 0 if amps <= 0 else max(min_a, min(max_a, amps))
            if amps > 0:
                self.ev_manual_a[eid] = amps
            ok = await self._send_ev_limit(eid, d, amps, now)
            text = f"{amps} A" if amps else "paused (0 A)"
        elif action == "pause":
            ok = await self._send_ev_limit(eid, d, 0, now)
            text = "paused (0 A, Charge Control stays on)"
        elif action == "resume":
            amps = self.ev_manual_current(eid)
            ok = await self._send_ev_limit(eid, d, amps, now)
            text = f"resumed at {amps} A"
        elif action == "start":
            if not charge_sw:
                raise ValueError("No Charge Control switch configured for this charger")
            avail = d.get(CONF_EV_AVAILABILITY_SWITCH)
            av_state = self.hass.states.get(avail) if avail else None
            if av_state is not None and av_state.state == "off":
                await self._safe_call("switch", "turn_on", {"entity_id": avail}, blocking=True)
            amps = self.ev_manual_current(eid)
            await self._send_ev_limit(eid, d, amps, now)
            ok = await self._safe_call("switch", "turn_on", {"entity_id": charge_sw}, blocking=True)
            text = f"started at {amps} A"
        elif action == "stop":
            if not charge_sw:
                raise ValueError("No Charge Control switch configured for this charger")
            ok = await self._safe_call("switch", "turn_off", {"entity_id": charge_sw}, blocking=True)
            text = "stopped (Charge Control off)"
        else:
            raise ValueError(f"Unknown action {action}")
        if not ok:
            raise ValueError(f"The charger did not accept the command ({action})")
        self._ev_last_action[eid] = f"manual: {text} {now:%H:%M}"
        self.schedule_save()
        await self.async_request_refresh()

    # ------------------------------------------------------------------ EV target SoC
    def ev_target_soc(self, eid: str) -> float:
        """Charge target: the car's own target SoC entity if configured, else the PC number."""
        d = self.device_cfg(eid)
        ext = self._read_float(d.get(CONF_EV_TARGET_SOC_ENTITY))
        return float(ext) if ext is not None else float(self.target_soc.get(eid, 80.0))

    async def async_set_ev_target_soc(self, eid: str, value: float) -> None:
        d = self.device_cfg(eid)
        ext = d.get(CONF_EV_TARGET_SOC_ENTITY)
        if ext:
            await self._safe_call(ext.split(".", 1)[0], "set_value", {"entity_id": ext, "value": float(value)})
        self.target_soc[eid] = float(value)
        await self.async_settings_changed(reprice=False)

    async def async_release_device(self, eid: str) -> None:
        """Called when a device is set to Uncommitted: hand it back in a sane state."""
        if eid not in self.device_entries:
            return
        d = self.device_cfg(eid)
        dtype = DeviceType(d[CONF_DEVICE_TYPE])
        target = d.get(CONF_TARGET_ENTITY)
        if dtype == DeviceType.CLIMATE_HEATING and target:
            temp = self._read_float(d.get(CONF_COMFORT_TEMP_ENTITY)) or 21.0
            await self._safe_call("climate", "set_temperature", {"entity_id": target, "temperature": temp})
        elif dtype == DeviceType.CLIMATE_HOTWATER and target:
            if target.startswith("climate."):
                temp = self._read_float(d.get(CONF_NOMINAL_TEMP_ENTITY)) or 65.0
                await self._safe_call("climate", "set_temperature", {"entity_id": target, "temperature": temp})
            else:
                await self._safe_call(target.split(".", 1)[0], "turn_on", {"entity_id": target})
        elif dtype in (DeviceType.SWITCH, DeviceType.PIPE_HEATING) and target:
            await self._safe_call(target.split(".", 1)[0], "turn_on", {"entity_id": target})
        elif dtype == DeviceType.EV_CHARGER:
            # the TxDefaultProfile stays on the charger: hand it back at the manual current
            # (full current unless set on the card), so the charger is not left paused
            self._ev_pause_since.pop(eid, None)
            await self._send_ev_limit(eid, d, self.ev_manual_current(eid), dt_util.now())
        self._last_ev_target_a.pop(eid, None)

    # ------------------------------------------------------------------ heater mode / fan (2.18.0)
    def climate_normal_modes(self, eid: str) -> tuple[str | None, str | None, Any]:
        """(normal mode, normal fan, state) for a heating device – each None when not set, not
        supported by the device, or the device is not a climate entity."""
        d = self.device_cfg(eid)
        target = d.get(CONF_TARGET_ENTITY) or ""
        if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HEATING or not target.startswith("climate."):
            return None, None, None
        st = self.hass.states.get(target)
        if st is None or st.state in ("unknown", "unavailable"):
            return None, None, st
        hvac = d[CONF_CONTROL_HVAC_MODE] if CONF_CONTROL_HVAC_MODE in d else DEFAULT_HVAC_MODE
        fan = d[CONF_CONTROL_FAN_MODE] if CONF_CONTROL_FAN_MODE in d else DEFAULT_FAN_MODE
        h, f = normal_modes(hvac, fan, st.attributes or {})
        return h, f, st

    def climate_mode_deviation(self, eid: str) -> list[str]:
        h, f, st = self.climate_normal_modes(eid)
        return mode_deviations(st.state, st.attributes or {}, h, f) if st is not None and (h or f) else []

    def _mode_manual_text(self, eid: str) -> str | None:
        """'fan Silent' while a committed heater is not in its normal mode / fan (for the card)."""
        try:
            h, f, st = self.climate_normal_modes(eid)
            devs = mode_deviations(st.state, st.attributes or {}, h, f) if st is not None and (h or f) else []
            return describe_modes(st.state, st.attributes or {}, devs) if devs else None
        except Exception:  # noqa: BLE001
            return None

    def zone_modes_off_normal(self, zid: str) -> bool:
        return any(self.committed.get(e, False) and self.climate_mode_deviation(e)
                   for e in self.device_entries if self.device_cfg(e).get(CONF_ZONE_ID) == zid)

    async def async_restore_climate_modes(self, eid: str, reason: str = "") -> list[str]:
        """Set the heater's normal mode and fan (only what differs). Returns what was changed."""
        h, f, st = self.climate_normal_modes(eid)
        if st is None or not (h or f):
            return []
        devs = mode_deviations(st.state, st.attributes or {}, h, f)
        entity = self.device_cfg(eid).get(CONF_TARGET_ENTITY)
        changed = []
        if "mode" in devs and await self._safe_call("climate", "set_hvac_mode", {"entity_id": entity, "hvac_mode": h}):
            changed.append("mode")
        if "fan" in devs and await self._safe_call("climate", "set_fan_mode", {"entity_id": entity, "fan_mode": f}):
            changed.append("fan")
        if changed:
            _LOGGER.info("%s: %s set back to normal (%s)", self.device_entries[eid].title, ", ".join(changed), reason)
        return changed

    def _room_temp_now(self, eid: str) -> float | None:
        d = self.device_cfg(eid)
        t = self._read_float(d.get(CONF_ROOM_TEMP_SENSOR))
        if t is None:
            st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
            try:
                t = float(st.attributes.get("current_temperature")) if st else None
            except (TypeError, ValueError):
                t = None
        return t

    async def _async_watch_climate_modes(self, now: datetime) -> None:
        """Committed heaters: a manual mode / fan may stay while the room keeps its temperature.
        Too cold for SHORTFALL_MINUTES -> set back + warning. Every night -> set back."""
        reset_hour = int(self.control.climate_reset_hour)
        today = now.date().isoformat()
        for eid in list(self.device_entries):
            if not self.committed.get(eid, False):
                self._mode_short_since.pop(eid, None)
                continue
            h, f, st = self.climate_normal_modes(eid)
            if st is None or not (h or f):
                continue
            devs = mode_deviations(st.state, st.attributes or {}, h, f)
            # nightly: back to normal on every committed heater (once per night)
            if now.hour == reset_hour and self._mode_reset_day.get(eid) != today:
                self._mode_reset_day[eid] = today
                if devs:
                    await self.async_restore_climate_modes(eid, "nightly reset")
                self._mode_short_since.pop(eid, None)
                continue
            if not devs:
                self._mode_short_since.pop(eid, None)
                continue
            # can the room hold its temperature? (not when Power Controller itself holds the heat back)
            target = value_at(self.plan_result.targets.get(eid), self.plan_idx(now))
            room = self._room_temp_now(eid)
            zid = self.device_cfg(eid).get(CONF_ZONE_ID)
            alloc = self.allocations.get(eid)
            limited = self.warning_active or self.safe_mode_active or (alloc is not None and alloc.allowed_kw <= 0.01)
            too_cold = (target is not None and room is not None and not limited
                        and not self.zone_opening_block(zid)
                        and room < float(target) - self.control.climate_shortfall_c)
            if not too_cold:
                self._mode_short_since.pop(eid, None)
                continue
            since = self._mode_short_since.setdefault(eid, now)
            if (now - since).total_seconds() < SHORTFALL_MINUTES * 60:
                continue
            was = describe_modes(st.state, st.attributes or {}, devs)
            changed = await self.async_restore_climate_modes(eid, "room too cold")
            self._mode_short_since.pop(eid, None)
            if changed:
                normal = ", ".join(x for x in (f"mode {h}" if h and "mode" in changed else "",
                                                f"fan {f}" if f and "fan" in changed else "") if x)
                self._mode_restored[eid] = (now, (
                    f"{self.device_entries[eid].title}: the room is {room:.1f} °C, target {float(target):.1f} °C, with "
                    f"{was} for {SHORTFALL_MINUTES}+ minutes. Set back to {normal}. Change it again if you need it "
                    f"quiet – it is set back every night at {reset_hour:02d}:00 anyway."))

    # ------------------------------------------------------------------
    # Loop 4: learning & legionella
    # ------------------------------------------------------------------
    @callback
    def _handle_slow_loop(self, now: datetime) -> None:
        self.hass.async_create_task(self._async_run_slow_loop(dt_util.now()))

    async def _async_run_slow_loop(self, now: datetime) -> None:
        try:
            await self._async_watch_climate_modes(now)
        except Exception:  # noqa: BLE001 – never stop the learning loop
            _LOGGER.exception("Heater mode / fan watch failed")
        self.sync_cop_tables()
        t_out = self.outdoor_now()
        for zid, zone in self.zones.items():
            zone_devs = [eid for eid in self.device_entries if self.device_cfg(eid).get(CONF_ZONE_ID) == zid]
            t_curr = self.zone_room_temp(zid)              # 2.30.1: one room, one temperature
            for eid in zone_devs:
                if self.floor_in_room(eid):
                    self._learn_floor(eid, now)
            if t_curr is None:
                continue
            # 2.21.1: another room thermometer -> the old model describes another reading; start again.
            # 2.22.0: so does switching to / from floor-sensor mode (another kind of model, other start values)
            floor = self.zone_is_floor(zid)
            sensors = sorted(str(self.device_cfg(e).get(CONF_ROOM_TEMP_SENSOR)) for e in self.zone_temp_devices(zid)
                             if self.device_cfg(e).get(CONF_ROOM_TEMP_SENSOR)) + (["floor"] if floor else [])
            known = self.zone_sensors.get(zid)
            seed = self.zone_seed(zid)
            fresh_floor = (known is None or "floor" not in known) and floor
            if not zone.manual and ((known is not None and known != sensors) or (fresh_floor and seed
                                                                              and (zone.seed_alpha, zone.seed_beta) != seed)):
                _LOGGER.info("Zone %s: room temperature sensor / floor mode changed (%s -> %s) – thermal model reset",
                             zid, known, sensors)
                if seed:
                    zone.seed_alpha, zone.seed_beta = seed
                zone.reset()
                self.warmup_margin.pop(zid, None)
                self._last_zone_sample.pop(zid, None)
                self._zone_power_acc.pop(zid, None)
            self.zone_sensors[zid] = sensors
            # 2.18.0: a heater in another mode / fan delivers other heat than the model assumes -> no learning
            # 2.23.0: outdoor openings, and inner doors open to a zone with another temperature
            other = (self.zone_cfg.get(zid) or {}).get("other_heat") or OTHER_HEAT_NONE
            window_open = (bool(self.zone_opening_block(zid)) or self.zone_modes_off_normal(zid)
                           or (other == OTHER_HEAT_EMPTY and self.zone_other_heat_block(zid, now) is not None))
            prev = self._last_zone_sample.get(zid)
            # 2.22.0: the heat over the step is the AVERAGE of the power read every minute – an on/off
            # heater read once per step is 0 or full power by chance, which teaches the model nonsense
            powers = [self.device_power(e) for e in zone_devs]
            acc = self._zone_power_acc.setdefault(zid, [0.0, 0, False])
            acc[0] += sum(kw * self.heat_per_kw_now(e)
                          for e, (kw, _src) in zip(zone_devs, powers))
            acc[1] += 1
            # 2.21.1: "assumed" power (no power sensor, no heating/idle from the device) is what the
            # plan allows, not what the heater did – learning from it confirms the plan's own guess
            acc[2] = acc[2] or any(src == "assumed" for _kw, src in powers)
            if prev is None or window_open:
                if window_open:
                    zone.skipped += 1
                self._last_zone_sample[zid] = (now, t_curr)
                self._zone_power_acc.pop(zid, None)
                continue
            dt_h = (now - prev[0]).total_seconds() / 3600.0
            if dt_h >= 0.24:
                heat_kw = acc[0] / max(1, acc[1])
                assumed = acc[2]
                self._zone_power_acc.pop(zid, None)
                self._last_zone_sample[zid] = (now, t_curr)
                # a floor held at its setpoint by the thermostat: the reading barely moves -> nothing to learn
                holding = floor and abs(t_curr - prev[1]) < FLOOR_LEARN_MIN_DELTA_C
                if assumed or holding:
                    zone.skipped += 1
                    continue
                ref = self.zone_ref_temp(zid, t_out)
                if other == OTHER_HEAT_PAUSE:
                    watch = self.external_heat.setdefault(zid, ExternalHeatWatch())
                    if watch.observe(now, prev[1], t_curr, ref, heat_kw, dt_h, zone.alpha, zone.beta,
                                     zone.seed_alpha, zone.seed_beta):
                        watch.roll_back(zone)
                        _LOGGER.info("Zone %s: the room gets warmer than its heaters explain – learning paused", zid)
                    if watch.active(now):
                        zone.skipped += 1
                        continue
                    watch.snapshot(zone)
                zone.update_rls(prev[1], t_curr, ref, heat_kw, dt_h, window_open=False, now=now)

        for eid in self.device_entries:
            d = self.device_cfg(eid)
            if d.get(CONF_DEVICE_TYPE) != DeviceType.CLIMATE_HOTWATER:
                continue
            water = self.water_temp_c(d, HOTWATER_SENSOR_WARN_S)   # stale readings neither teach nor count
            # hot-water model learns when the tank has a (fresh) temperature AND a power sensor
            if water is not None and d.get(CONF_POWER_SENSOR):
                tank = self.tanks.get(eid)
                if tank is None:
                    nominal = float(d.get(CONF_NOMINAL_POWER_KW) or 2.0)
                    tank = self.tanks[eid] = HotWaterModel(
                        device_id=eid, volume_l=float(d.get(CONF_TANK_VOLUME_L) or 200.0),
                        seed_daily_kwh=float(d.get(CONF_DAILY_QUOTA_HOURS) or 3.0) * nominal * 0.85)
                tank.volume_l = float(d.get(CONF_TANK_VOLUME_L) or tank.volume_l)
                tank.update(now, water, self._read_float(d.get(CONF_POWER_SENSOR)),
                            self.is_workday(now.date()))
            if not self.store.data.get("legionella_last_ok", {}).get(eid):
                self.store.data.setdefault("legionella_first_seen", {}).setdefault(eid, now.isoformat())
            reserved = self.plan_result.legionella_hours.get(eid) or []
            if d.get(CONF_WATER_TEMP_SENSOR):
                hot = water is not None and water >= self.legionella_cfg(d)[0]
            else:
                # No sensor: count the reserved cycle as done when the element actually ran at power
                hot = 0 in reserved and self.get_device_live_power_kw(eid) > 0.5 * float((d.get(CONF_NOMINAL_POWER_KW) or 2.0))
            self._legionella_high_minutes[eid] = (self._legionella_high_minutes.get(eid, 0.0) + 1.0) if hot else 0.0
            # 2.29.0: temperature and hold time per tank; without a thermometer the element must run 2 h
            need = self.legionella_cfg(d)[1] if d.get(CONF_WATER_TEMP_SENSOR) else max(120.0, self.legionella_cfg(d)[1])
            if self._legionella_high_minutes[eid] >= max(1.0, need):
                last = self.store.data.setdefault("legionella_last_ok", {}).get(eid)
                last_ts = dt_util.parse_datetime(last) if last else None
                # 2.30.0: stays met for as long as the tank stays hot; the days count from when it cools
                self.store.data["legionella_last_ok"][eid] = now.isoformat()
                if last_ts is None or now - last_ts > timedelta(hours=12):     # not again and again in a hot tank
                    self.hass.async_create_task(self.async_run_planner())
        self.schedule_save()

    # ------------------------------------------------------------------
    def own_entity_id(self, domain: str, unique_id: str) -> str | None:
        """entity_id of one of our own entities (cached; follows user renames)."""
        key = (domain, unique_id)
        if self._entity_cache.get(key) is None:
            self._entity_cache[key] = er.async_get(self.hass).async_get_entity_id(domain, DOMAIN, unique_id)
        return self._entity_cache[key]

    @staticmethod
    def legionella_cfg(d: dict[str, Any]) -> tuple[float, float]:
        """2.29.0: (temperature °C, minutes it must be kept) that count as legionella treatment."""
        def num(key: str, default: float) -> float:
            try:
                return float(d.get(key) if d.get(key) is not None else default)
            except (TypeError, ValueError):
                return float(default)
        return num(CONF_LEGIONELLA_TEMP_C, HOTWATER_LEGIONELLA_C), max(0.0, num(CONF_LEGIONELLA_HOLD_MIN,
                                                                                HOTWATER_LEGIONELLA_HOLD_MIN))

    def legionella_from(self, eid: str) -> datetime | None:
        """2.30.0: the time the 7 days count from: the last approved cycle, or for a tank without one 7 days
        before it was first seen – its first cycle is due at once and gets the same day to run."""
        iso = self.store.data.get("legionella_last_ok", {}).get(eid)
        if iso:
            return dt_util.parse_datetime(iso)
        first = dt_util.parse_datetime(self.store.data.get("legionella_first_seen", {}).get(eid) or "")
        return first - timedelta(days=HOTWATER_LEGIONELLA_INTERVAL_DAYS) if first else None

    def legionella_status(self, eid: str, now: datetime | None = None) -> dict[str, Any]:
        """2.27.0: has the tank been hot enough within the normal interval between two cycles – by a
        planned cycle or by normal operation (the slow loop counts both the same way)?"""
        iso = self.store.data.get("legionella_last_ok", {}).get(eid)
        last = dt_util.parse_datetime(iso) if iso else None
        ok = last is not None and (now or dt_util.now()) - last < timedelta(days=HOTWATER_LEGIONELLA_INTERVAL_DAYS)
        # 2.30.0: without a thermometer only cycles that Power Controller runs itself can be seen
        seen = bool(self.device_cfg(eid).get(CONF_WATER_TEMP_SENSOR) if eid in self.device_entries else False) \
            or bool(self.committed.get(eid))
        since = self.legionella_from(eid)
        late = since is not None and (now or dt_util.now()) - since >= timedelta(days=HOTWATER_LEGIONELLA_WARN_DAYS)
        return {"legionella_interval_days": HOTWATER_LEGIONELLA_INTERVAL_DAYS, "legionella_ok": ok,
                "legionella_warn_days": HOTWATER_LEGIONELLA_WARN_DAYS, "legionella_overdue": late,
                "legionella_warn": seen and late, "legionella_seen": seen}

    def device_attributes(self, eid: str) -> dict[str, Any]:
        """Single attribute contract used by sensor.pc_<slug>_plan and the Lovelace cards.

        Time series are 24 h windows starting at the CURRENT hour (``window_start``); the full
        72-hour arrays are kept for the overview panel.
        """
        d = self.device_cfg(eid)
        dtype = d.get(CONF_DEVICE_TYPE)
        alloc = self.allocations.get(eid)
        live = self.get_device_live_power_kw(eid)
        p1, p2 = phase_pair_conductors(self.device_phase_pair(d))
        amps = round(power_kw_to_it_phase_amps(live), 2)
        # time until the next (non-urgent) command may be sent – command patience
        last = (self._last_ocpp_cmd_ts.get(eid) if dtype == DeviceType.EV_CHARGER else None) or self._last_switch_ts.get(eid)
        hold_s = 0
        if last is not None:
            min_s = (MIN_RELAY_SWITCH_SECONDS if dtype == DeviceType.SWITCH else PIPE_MIN_SWITCH_S
                     if dtype == DeviceType.PIPE_HEATING else self.command_interval_s(eid))
            hold_s = max(0, int(min_s - (dt_util.now() - last).total_seconds()))
        now = dt_util.now()
        committed = self.committed.get(eid, False) and (dtype != DeviceType.APPLIANCE or self.appliance_can_pause(eid))
        pnow = self.priority_now.get(eid, False)
        plan = self.plans_72h.get(eid, [None] * PLANNING_HORIZON_HOURS)
        setpoints = self.plan_result.setpoints.get(eid)
        status = alloc.status.value if alloc else DistStatus.UNCOMMITTED.value
        reason = alloc.reason if alloc else None
        window_start = now.replace(minute=0, second=0, microsecond=0)

        def cfg_value(key: str) -> float | None:
            return self._read_float(d.get(key))

        entities = {
            "plan": self.own_entity_id("sensor", f"{eid}_plan"),
            "committed": self.own_entity_id("switch", f"{eid}_committed"),
            "priority_now": self.own_entity_id("switch", f"{eid}_priority_now"),
            "plan_priority": self.own_entity_id("number", f"{eid}_plan_priority"),
            "control": d.get(CONF_TARGET_ENTITY),
            "comfort_temp": d.get(CONF_COMFORT_TEMP_ENTITY),
            "eco_temp": d.get(CONF_ECO_TEMP_ENTITY),
            "nominal_temp": d.get(CONF_NOMINAL_TEMP_ENTITY),
            "min_temp": d.get(CONF_MIN_TEMP_ENTITY),
            "room_temp": d.get(CONF_ROOM_TEMP_SENSOR),
            "water_temp": d.get(CONF_WATER_TEMP_SENSOR),
            "power": d.get(CONF_POWER_SENSOR),
            # 2.30.3: a value on the card opens the dialog of the entity it comes from
            "pc_power": self.own_entity_id("sensor", f"{eid}_power"),
            "pc_status": self.own_entity_id("sensor", f"{eid}_dist_status"),
        }
        extra: dict[str, Any] = {}
        appl_ui = None
        if dtype == DeviceType.CLIMATE_HEATING:
            entities["oot_temp"] = d.get(CONF_OOT_TEMP_ENTITY)
            entities["air_temp"] = d.get(CONF_AIR_TEMP_SENSOR)
            entities["temp_offset"] = self.own_entity_id("number", f"{eid}_temp_offset")
            if self.room_type(eid) == ROOM_BEDROOM:
                entities["room_state"] = self.own_entity_id("select", f"{eid}_bedroom_state")
            extra = {"room_type": self.room_type(eid),
                     "room_state": self.bedroom_state(eid) if self.room_type(eid) == ROOM_BEDROOM else None,
                     "current_temp": cfg_value(CONF_ROOM_TEMP_SENSOR), "comfort_temp": cfg_value(CONF_COMFORT_TEMP_ENTITY),
                     "eco_temp": cfg_value(CONF_ECO_TEMP_ENTITY), "comfort_during": d.get(CONF_COMFORT_DURING),
                     "temp_offset": self.temp_offset.get(eid, 0.0),
                     "heater_kind": d.get(CONF_HEATER_KIND, HEATER_ON_OFF), "cop_now": self.cop_now(eid),
                     "floor_sensor_mode": self.is_floor(eid), "air_temp": self.air_temp_c(eid) if self.is_floor(eid) else None,
                     "target_now": self.target_now(eid, now),
                     "window_hold": bool(self._window_hold_dev.get(eid)) and bool(committed)}
        elif dtype == DeviceType.CLIMATE_HOTWATER:
            extra = {"current_temp": cfg_value(CONF_WATER_TEMP_SENSOR), "nominal_temp": cfg_value(CONF_NOMINAL_TEMP_ENTITY),
                     "min_temp": cfg_value(CONF_MIN_TEMP_ENTITY),
                     "legionella_last_ok": self.store.data.get("legionella_last_ok", {}).get(eid),
                     **self.legionella_status(eid),
                     "legionella_temp_c": self.legionella_cfg(d)[0], "legionella_hold_min": self.legionella_cfg(d)[1],
                     "sensor_health": self.hotwater_health(eid),
                     "device_warnings": self.hotwater_warnings(eid)}
        elif dtype == DeviceType.EV_CHARGER:
            fin = self.finish_by.get(eid)
            dl_on = self.ev_deadline_enabled.get(eid, True)
            min_on = self.ev_min_soc_enabled.get(eid, True)
            min_dl = ev_min_soc_deadline(self.ev_session_start.get(eid), self.ev_min_since.get(eid)) if min_on else None
            entities.update(target_soc=d.get(CONF_EV_TARGET_SOC_ENTITY) or self.own_entity_id("number", f"{eid}_target_soc"),
                            finish_by=self.own_entity_id("datetime", f"{eid}_finish_by"),
                            deadline_enabled=self.own_entity_id("switch", f"{eid}_deadline_enabled"),
                            min_soc_enabled=self.own_entity_id("switch", f"{eid}_min_soc_enabled"),
                            min_soc=self.own_entity_id("number", f"{eid}_min_soc"),
                            soc=d.get(CONF_EV_SOC_SENSOR), connected=d.get(CONF_EV_CONNECTED_SENSOR),
                            car_current_limit=d.get(CONF_EV_CAR_LIMIT_ENTITY),
                            connector_status=d.get(CONF_EV_STATUS_SENSOR),
                            offered_current=d.get(CONF_EV_OFFERED_SENSOR),
                            session_energy=d.get(CONF_EV_SESSION_ENERGY_SENSOR),
                            charging_current=d.get(CONF_EV_CURRENT_SENSOR),
                            charge_switch=d.get(CONF_EV_CHARGE_SWITCH),
                            transaction=d.get(CONF_EV_TRANSACTION_SENSOR),
                            availability_switch=d.get(CONF_EV_AVAILABILITY_SWITCH),
                            car_location=d.get(CONF_EV_LOCATION), car_outdoor=d.get(CONF_EV_OUTDOOR_SENSOR),
                            car_timer=d.get(CONF_EV_TIMER_SWITCH), car_timer_start=d.get(CONF_EV_TIMER_START),
                            car_timer_stop=d.get(CONF_EV_TIMER_STOP), car_climate=d.get(CONF_EV_CLIMATE_ENTITY),
                            car_climate_request=d.get(CONF_EV_CLIMATE_REQUEST),
                            car_climate_left=d.get(CONF_EV_CLIMATE_LEFT))
            extra = {"soc": cfg_value(CONF_EV_SOC_SENSOR), "target_soc": self.ev_target_soc(eid),
                     "target_soc_source": "car" if d.get(CONF_EV_TARGET_SOC_ENTITY) else "power_controller",
                     "transaction_id": self.ev_transaction_id(d),
                     "last_command_kind": self._last_ev_cmd_kind.get(eid),
                     "last_action": self._ev_last_action.get(eid),
                     "charge_switch_on": bool(d.get(CONF_EV_CHARGE_SWITCH) and self.hass.states.get(d.get(CONF_EV_CHARGE_SWITCH))
                                              and self.hass.states.get(d.get(CONF_EV_CHARGE_SWITCH)).state == "on"),
                     "finish_by": fin.isoformat() if (fin and dl_on) else None,
                     "deadline_enabled": dl_on,
                     "min_soc_enabled": min_on, "min_soc": self.ev_min_soc.get(eid, 30.0),
                     "min_soc_deadline": min_dl.isoformat() if min_dl else None,
                     "min_soc_unmet_kwh": self.plan_result.ev_min_unmet.get(eid),
                     "session_start": self.ev_session_start.get(eid).isoformat() if self.ev_session_start.get(eid) else None,
                     "connected": self.ev_plugged_in(d),
                     "charging": self.ev_is_charging(eid, d),
                     "connector_status": self.ev_status(d)[0],
                     "connector_status_text": self.ev_status(d)[1],
                     "offered_current_a": cfg_value(CONF_EV_OFFERED_SENSOR),
                     "charging_current_a": cfg_value(CONF_EV_CURRENT_SENSOR),
                     "session_energy_kwh": cfg_value(CONF_EV_SESSION_ENERGY_SENSOR),
                     "car_current_limit_a": cfg_value(CONF_EV_CAR_LIMIT_ENTITY),
                     "max_current_a": self.ev_max_current_a(d),
                     "ev_warnings": list(self.ev_warnings.get(eid, {}).values()),
                     **self._ev_finish_attrs(eid, now),
                     **self.ev_car_attributes(eid, d, now),
                     "commanded_current_a": self._last_ev_target_a.get(eid),
                     "ev_events": list(self._ev_events.get(eid, []))[-10:],
                     "opt_current_a": [round(x * 1000.0 / 230.0) for x in self.ev_opt_range_kw(d)],
                     "min_current_a": int(d.get(CONF_EV_MIN_CURRENT_A) or 6),
                     "manual_current_a": self.ev_manual_current(eid)}
        elif dtype == DeviceType.SIMPLE_APPLIANCE:
            st = self.simple_status(eid, now)
            entities.update(committed=None, priority_now=None, state=d.get(CONF_SA_STATE_ENTITY))
            extra = {"running": st["running"], "run_kwh": st["run_kwh"], "run_minutes": round(st["duration_h"] * 60),
                     "runs_per_day": st["runs_per_day"], "daily_kwh": st["daily_kwh"],
                     "remaining_min": round(st["remaining_h"] * 60) if st["running"] else None,
                     "short_run": st["short"]}
        elif dtype == DeviceType.APPLIANCE:
            s_ = self.appliance_status(eid, now)
            entities.update(committed=None, priority_now=None, **{f"appl_{k}": v for k, v in s_["roles"].items()})
            iso = lambda v: v.isoformat() if v else None  # noqa: E731
            extra = {"appliance_state": pretty_state(s_["state"]), "appliance_state_raw": s_["state"],
                     "appliance_state_class": s_["state_class"],
                     "program": s_["program"], "program_name": s_["program_name"],
                     "start_at": iso(s_["start_at"]), "finish_at": iso(s_["finish_at"]),
                     "remaining_h": s_["remaining_h"], "progress": s_["progress"],
                     "expected_kwh": s_["expected_kwh"], "expected_duration_h": s_["expected_duration_h"],
                     "program_learned": s_["learned"], "expected_source": s_["source"],
                     "programs_known": len(self.appliances[eid].programs) if eid in self.appliances else 0}
            ctl = self.appliance_control(eid)
            if ctl is not None:
                extra["control"] = self.appliance_control_view(eid, ctl, s_)
                extra["program_base"] = split_key(s_["program"])[0]
                if committed:
                    appl_ui, extra["dist_note"] = self._limiter_status(eid, s_)
                elif self.committed.get(eid):
                    extra["dist_note"] = "no pause button in Home Assistant, so the limiter cannot pause it"
            elif (missing := self.appliance_device_missing(eid)):
                extra["device_warnings"] = [missing]
        elif dtype == DeviceType.SWITCH:
            entities.update(runtime_hours=self.own_entity_id("number", f"{eid}_runtime_hours"))
            extra = {"runtime_required_h": self.runtime_hours.get(eid, 2.0),
                     "runtime_today_h": round(self._day_runtime_h.get(eid, 0.0), 2)}
        elif dtype == DeviceType.PIPE_HEATING:
            extra = self.pipe_attributes(eid, d, now)
            entities["pipe_temp"] = d.get(CONF_PIPE_TEMP_SENSOR)
            entities["pipe_outdoor"] = {"own": d.get(CONF_PIPE_OUTDOOR_SENSOR), "weather": self._hub_cfg().get(CONF_WEATHER_ENTITY),
                                        "sensor": self._hub_cfg().get(CONF_OUTDOOR_TEMP_SENSOR)}.get(extra["pipe_out_source"])

        if dtype != DeviceType.CLIMATE_HOTWATER:       # 2.21.0: dead control / power / temperature entities
            dw = self.device_dead_warnings(eid)
            if dw:
                extra["device_warnings"] = list(extra.get("device_warnings") or []) + dw
        return {
            "entry_id": eid,
            "name": self.device_entries[eid].title,
            "device_type": dtype,
            "committed": committed,
            "priority_now": pnow,
            "plan_priority": self.plan_priority.get(eid, 5),
            "dist_priority": self.dist_priority.get(eid, 5),
            "dist_status": status,
            "dist_reason": reason,
            "ui_status": appl_ui or ui_status(committed, pnow, status if committed else None, reason, live, self.warning_active),
            "allocated_kw": alloc.allowed_kw if alloc else 0.0,
            "lent_kw": round(alloc.lent_kw, 3) if alloc else 0.0,
            "live_kw": round(live, 3),
            "nominal_kw": float((d.get(CONF_NOMINAL_POWER_KW) or 0.0)),
            "phase_pair": self.device_phase_pair(d),
            "phase_currents": {"L1": 0.0, "L2": 0.0, "L3": 0.0} | {p1: amps, p2: amps},
            "hold_remaining_s": hold_s,
            "window_start": window_start.isoformat(),
            "plan_24h": plan_window(plan, self.plan_start, now, 24),
            "setpoint_24h": plan_window(setpoints, self.plan_start, now, 24) if setpoints else None,
            "target_24h": plan_window(self.plan_result.targets.get(eid), self.plan_start, now, 24)
            if self.plan_result.targets.get(eid) else None,
            "predicted_temp_24h": plan_window(self.plan_result.predicted_temps.get(eid), self.plan_start, now, 24)
            if self.plan_result.predicted_temps.get(eid) else None,
            # from the 15-minute plan: "next 21:30" / "planned now" instead of the hour start
            "next_action": next_action((self.ev_charge_plan(eid) if dtype == DeviceType.EV_CHARGER
                                        else self.plans_15m.get(eid)) or plan,
                                       self.plan_slots.setpoints.get(eid) if self.plans_15m.get(eid) else setpoints,
                                       self.plan_start, now, 1.0 / max(1, self.plan_spp) if self.plans_15m.get(eid) else 1.0),
            "has_power_sensor": bool(d.get(CONF_POWER_SENSOR)),
            "mode_manual": self._mode_manual_text(eid) if committed else None,
            "power_source": self.device_power(eid)[1],
            "plan_start": self.plan_start.isoformat() if self.plan_start else None,
            "plan_15m_24h": (self.plans_15m.get(eid) or [])[self.slot_idx(now) - self.slot_idx(now) % self.plan_spp:][:24 * self.plan_spp],
            "slots_per_hour": self.plan_spp,
            "last_command": self._last_command_info(eid),
            "plan_72h": plan,
            "setpoint_72h": setpoints,
            "predicted_temp_72h": self.plan_result.predicted_temps.get(eid),
            "commanded_setpoint": self.commanded_setpoint.get(eid),
            "legionella_hours": self.plan_result.legionella_hours.get(eid),
            "unmet": self.plan_result.unmet.get(eid),
            "energy_today_kwh": round(self._day_energy_kwh.get(eid, 0.0), 3),
            "entities": entities,
            "forecast_only": eid in self.plan_result.forecast_only,
            "governor": self.governor_payload(eid, d),
            "governor_enabled": bool(d.get(CONF_ENABLE_PI_GOVERNOR)),
            **extra,
        }

    def governor_payload(self, eid: str, d: dict[str, Any]) -> dict[str, Any] | None:
        """2.30.3: the regulator for the card. ``setpoint_out`` is what it has calculated, and that is not
        always what the device has: the time between two commands and the smallest change hold it back.
        ``setpoint_valid`` is the same value as the device would get it (its own steps and range)."""
        g = self.distributor.pi_diag.get(eid) if d.get(CONF_ENABLE_PI_GOVERNOR) else None
        if g is None:
            return None
        st = self.hass.states.get(d.get(CONF_TARGET_ENTITY) or "")
        attrs = (st.attributes if st else None) or {}
        return {**g, "setpoint_valid": climate_valid_temp(g["setpoint_out"], attrs.get("min_temp"), attrs.get("max_temp"),
                                                          attrs.get("target_temp_step")),
                "min_step": self.control.temp_min_delta_c, "paused": self._governor_pause.get(eid)}

    def target_now(self, eid: str, now: datetime) -> float | None:
        """2.29.1: the temperature a room should have in this quarter (eco while a window is open)."""
        target = value_at(self.plan_slots.targets.get(eid), self.slot_idx(now))
        eco = self._read_float(self.device_cfg(eid).get(CONF_ECO_TEMP_ENTITY))
        if target is not None and eco is not None and self._window_hold_dev.get(eid):
            target = min(target, eco + self.temp_offset.get(eid, 0.0))
        return None if target is None else round(float(target), 1)

    def _aligned_15m(self, arr: list | None, start: datetime) -> list:
        """15-minute series aligned with the plan start (288 entries)."""
        ps = self.price_series
        if not arr or ps is None or not ps.timestamps:
            return []
        off = int((start - ps.timestamps[0]).total_seconds() // 900)
        return [arr[off + i] if 0 <= off + i < len(arr) else None for i in range(PLANNING_HORIZON_HOURS * 4)]

    def _settings_entities(self) -> list[dict]:
        """Groups of the hub's own editable entities for the panel's Settings page."""
        hub = self.hub_entry.entry_id

        def ent(domain: str, key: str) -> str | None:
            return self.own_entity_id(domain, f"{hub}_{key}")

        groups = [
            # 2.17.2: shown on Settings → Prices (energy price section / grid prices section)
            ("Price model", [("select", "price_model"), ("number", "vat")]),
            ("Norgespris vs. spot comparison", [("select", "shadow_model"), ("number", "shadow_extra_fee")]),
            ("Capacity step", [("select", "tariff"), ("number", "capacity_buffer")]),
            ("House", [("select", "mode"), ("select", "occupancy_select"), ("select", "priority_profile"),
                       *((("datetime", "arrival_time"), ("datetime", "departure_time"))
                         if self.residence_type == RESIDENCE_PART_TIME
                         else (("datetime", "departure_time"), ("datetime", "arrival_time"))),
                       ("number", "baseload_24h"), ("number", "baseload_daytime")]),
            ("Heating comfort", [("number", "comfort_tolerance")]),
            ("Heater mode & fan", [("number", "climate_shortfall"), ("number", "climate_reset_hour"),
                                   ("number", "window_eco_hold")]),
            # 2.24.0: everything about EV charging in one place
            ("EV charging", [("number", "ev_opt_min"), ("number", "ev_opt_max"),
                             ("number", "ev_loss_warm"), ("number", "ev_loss_cold"),
                             ("number", "ev_preheat_mild"), ("number", "ev_preheat_cold"),
                             ("number", "ev_pause_penalty"), ("number", "ev_min_block"),
                             ("number", "ev_delay_penalty"), ("number", "ev_min_step")]),
            ("Limits & command patience", [("number", "internal_limit"), ("number", "cmd_interval"), ("number", "regulated_interval"),
                                           ("number", "setpoint_min_step")]),
            ("Before an arrival", [("number", "arrival_warm_c"), ("number", "arrival_warm_h"),
                                   ("number", "arrival_cold_c"), ("number", "arrival_cold_h")]),
            ("Decision log", [("number", "log_days")]),
        ]
        out = []
        for title, items in groups:
            ids = [{"id": ent(dom, key), "key": key} for dom, key in items]
            out.append({"title": title, "entities": [i for i in ids if i["id"]],
                        **({"section": {"Capacity step": "tar", "Price model": "price",
                                        "Norgespris vs. spot comparison": "price", "Before an arrival": "sch"}.get(title)}
                           if title in ("Capacity step", "Price model", "Norgespris vs. spot comparison",
                                        "Before an arrival") else {})})
        return out

    def _last_command_info(self, eid: str) -> dict | None:
        ts = self._last_ocpp_cmd_ts.get(eid) or self._last_switch_ts.get(eid)
        if ts is None:
            return None
        val = self._last_ev_target_a.get(eid)
        return {"ts": ts.isoformat(), "value": val if val is not None else self.commanded_setpoint.get(eid),
                "unit": "A" if val is not None else "°C"}

    def house_payload(self, hours: int = 24) -> dict[str, Any]:
        """2.25.1: the house card (every user, read only) – Mode / Occupancy with their entities, the
        Arrival / Departure times, the booking calendar, and the plan on a high level for the next
        ``hours``: energy and cost per category, what starts next, occupancy per hour."""
        from .const import OCCUPANCY_LABELS
        now = dt_util.now()
        hub = self.hub_entry.entry_id
        hour0 = now.replace(minute=0, second=0, microsecond=0)
        off = int((hour0 - self.plan_start).total_seconds() // 3600) if self.plan_start else 0
        ps = self.price_series
        p_off = int((hour0 - ps.timestamps[0]).total_seconds() // 3600) if ps and ps.timestamps else 0
        prices = list(ps.total_price_72h) if ps else []
        price_at = lambda h: prices[h + p_off] if 0 <= h + p_off < len(prices) else None  # noqa: E731
        cats: dict[str, dict[str, float]] = {}
        upcoming = []
        for eid, entry in self.device_entries.items():
            d = self.device_cfg(eid)
            dtype = d.get(CONF_DEVICE_TYPE)
            plan = self.plans_72h.get(eid) or []
            cat = CATEGORY_BY_TYPE.get(str(dtype), "Other")
            c = cats.setdefault(cat, {"kwh": 0.0, "nok": 0.0})
            for h in range(hours):
                i = h + off
                kw = float(plan[i] or 0.0) if 0 <= i < len(plan) else 0.0
                frac = (60 - now.minute) / 60.0 if h == 0 else 1.0
                c["kwh"] += kw * frac
                pr = price_at(h)
                if pr is not None:
                    c["nok"] += kw * frac * pr
            if not self.committed.get(eid) or dtype in (DeviceType.APPLIANCE, DeviceType.SIMPLE_APPLIANCE):
                continue
            na = next_action(self.plans_15m.get(eid) or plan, self.plan_result.setpoints.get(eid), self.plan_start,
                             now, 1.0 / max(1, self.plan_spp) if self.plans_15m.get(eid) else 1.0)
            if na and dt_util.parse_datetime(na["start"]) < now + timedelta(hours=hours):
                upcoming.append({"name": entry.title, "type": str(dtype), "start": na["start"], "end": na["end"],
                                 "entity": self.own_entity_id("sensor", f"{eid}_plan"),
                                 "kwh": round(float(na.get("kwh") or 0.0), 2), "running": bool(na.get("running_now"))})
        upcoming.sort(key=lambda x: x["start"])
        occ = [OccupancyProfile.dominant_state(s) for s in self.occ_hour_states] if self.occ_hour_states else []
        o_off = int((hour0 - self.occ_start).total_seconds() // 3600) if self.occ_start else 0
        try:
            status = self.status_lines(now)            # 2.25.3: the same text as the status sensor
        except Exception:  # noqa: BLE001 – the card must load even if the status text fails
            status = []
        cats_out = [{"name": k, "kwh": round(v["kwh"], 2), "nok": round(v["nok"], 2)}
                    for k, v in sorted(cats.items(), key=lambda kv: -kv[1]["kwh"]) if v["kwh"] > 0.005]
        return {
            "now": now.isoformat(),
            "mode": self.mode.value, "modes": [m.value for m in GridMode],
            "occupancy": self.occupancy_state_now(), "occupancy_selected": self.occupancy_selected,
            "occupancy_scheduled": self.occupancy_scheduled_now(), "occupancy_labels": OCCUPANCY_LABELS,
            "residence": self.residence_type,
            "arrival_time": self.arrival_time.isoformat() if self.arrival_time else None,
            "departure_time": self.departure_time.isoformat() if self.departure_time else None,
            "entities": {
                "mode_select": self.own_entity_id("select", f"{hub}_mode"),
                "occupancy_select": self.own_entity_id("select", f"{hub}_occupancy_select"),
                "arrival_time": self.own_entity_id("datetime", f"{hub}_arrival_time"),
                "departure_time": self.own_entity_id("datetime", f"{hub}_departure_time"),
                # 2.30.3: behind the values on the card
                **{k: self.own_entity_id("sensor", f"{hub}_{k}") for k in ("status_text", "occupancy", "total_plan")},
            },
            "presence_source": self.presence.source,
            "booking": self.booking_payload(),
            "warning": bool(self.warning_active), "safe_mode": bool(self.safe_mode_active),
            "status": [{"icon": x["icon"], "text": x["text"], "level": x["level"]} for x in status],
            "plan": {
                "hours": hours, "solved": self.last_plan_ts.isoformat() if self.last_plan_ts else None,
                "kwh": round(sum(c["kwh"] for c in cats_out), 2), "nok": round(sum(c["nok"] for c in cats_out), 2),
                "categories": cats_out, "upcoming": upcoming[:8],
                "occupancy_24h": occ[o_off:o_off + hours] if 0 <= o_off < len(occ) else [],
                "price_24h": [price_at(h) for h in range(hours)],
                "unmet": {self.device_entries[e].title: round(v, 1) for e, v in self.plan_result.unmet.items()
                          if v > 0.1 and e in self.device_entries},
            },
        }

    def overview_payload(self) -> dict[str, Any]:
        """Everything the Power Controller overview panel shows, in one JSON message
        (websocket ``power_controller/overview``). Read-only."""
        from .const import PRICE_MODEL_LABELS

        now = dt_util.now()
        pe = self.price_engine
        ps = self.price_series
        pidx = self.plan_idx(now)
        start = self.plan_start or now.replace(minute=0, second=0, microsecond=0)
        horizon = PLANNING_HORIZON_HOURS

        price_now: dict[str, Any] = {}
        prices_72h: list[float | None] = []
        spot_72h: list[float | None] = []
        spot_fc_72h: list[bool | None] = []
        energy_72h: list[float | None] = []
        periods_72h: list[str | None] = []
        if ps is not None and ps.timestamps:
            off = int((start - ps.timestamps[0]).total_seconds() // 3600)

            def aligned(arr: list[Any]) -> list[Any]:
                return [arr[off + t] if 0 <= off + t < len(arr) else None for t in range(horizon)]

            prices_72h = aligned(ps.total_price_72h)
            vat = 1 + pe.vat_percent / 100.0
            spot_72h = [None if v is None else round(v * vat, 4) for v in aligned(ps.raw_spot_72h)]
            spot_fc_72h = aligned(ps.spot_is_forecast_72h)
            energy_72h = [None if v is None else round((v + pe.supplier_markup_nok) * vat, 4) for v in aligned(ps.spot_after_support_72h)]
            periods_72h = aligned(ps.grid_period_72h) if ps.grid_period_72h else []
            i = plan_index(ps.timestamps[0], now)
            if i < len(ps.total_price_72h):
                # 2.22.1: the energy part includes the supplier's mark-up (as its subtitle and the
                # chart's energy bars say); the grid part is what is left. Also shown: the energy
                # price under each price model (2.22.2).
                markup = pe.supplier_list(now.date()).supplier_markup_nok
                raw = float(ps.raw_spot_72h[i])
                month_kwh = pe.monthly_energy_kwh + self.energy_this_hour_kwh
                energy_now = round((ps.spot_after_support_72h[i] + markup) * vat, 4)
                price_now = {
                    "total": ps.total_price_72h[i],
                    "energy": energy_now,
                    "grid": round(ps.total_price_72h[i] - energy_now, 4),
                    "period": ps.grid_period_72h[i] if ps.grid_period_72h else None,
                    # 2.22.2: the energy price (incl. mark-up and VAT) under each price model
                    "energy_by_model": {m.value: round((pe.energy_price_for_model(m, raw, month_kwh, now.date()) + markup) * vat, 4)
                                        for m in PriceModel},
                    "spot_forecast": bool(ps.spot_is_forecast_72h[i]) if i < len(ps.spot_is_forecast_72h or []) else False,
                }

        version = pe.tariff_version(now.date())
        vatm = 1 + pe.vat_percent / 100.0
        today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tariff_today = []
        for h in range(24):
            ts = today0 + timedelta(hours=h)
            grid, fee, name = pe.grid_price_at(ts, self.is_workday(ts.date()))
            tariff_today.append({"hour": h, "price": round((grid + fee) * vatm, 4), "period": name})
        steps = sorted(version.capacity_steps, key=lambda st: (st.upper_kw <= 0, st.upper_kw))
        cap_steps = [{"upper_kw": st.upper_kw, "monthly_nok": round(version._ex_vat(st.monthly_nok, pe.vat_percent) * vatm, 0)}
                     for st in steps]

        occ_days = []
        for offset in range(7):
            day = (now + timedelta(days=offset)).date()
            base = today0 + timedelta(days=offset)
            sw = None
            if offset < 2:
                sw = self.own_entity_id("switch", f"{self.hub_entry.entry_id}_home_office_{'today' if offset == 0 else 'tomorrow'}")
            occ_days.append({
                "date": day.isoformat(),
                "workday": self.is_workday(day),
                "holiday": day.weekday() < 5 and not self.is_workday(day),
                "home_office": self.occupancy.is_home_office(day, self.is_workday(day)),
                "switch": sw,
                "quarters": [self.occupancy.state_at(base + timedelta(minutes=15 * q), self.is_workday) for q in range(96)],
            })

        rated = self.limiters.effective_phase_limits_a()
        shadow = None
        if self.shadow.enabled and self.shadow.month:
            shadow = self.shadow.month_summary(pe)
            shadow["rolling_12_months"] = self.shadow.rolling_12m(pe)
        elif self.shadow.enabled:
            # on, but no finished hour booked yet (just enabled, reset or restarted by an update)
            shadow = {"waiting": True, "shadow_model": self.shadow.shadow_model,
                      "rolling_12_months": self.shadow.rolling_12m(pe) if self.shadow.history else None}

        cfg = self._hub_cfg()
        from .const import (
            CONF_VOLTAGE_L12_SENSOR, CONF_VOLTAGE_L23_SENSOR, CONF_VOLTAGE_L31_SENSOR, OCCUPANCY_LABELS,
        )
        # live flow (distribution module): grid -> limiters -> distribution -> devices
        oa = self.limiters.oa.snapshot()
        committed_live = sum(self.get_device_live_power_kw(e) for e in self.device_entries if self.committed.get(e))
        uncommitted_live = sum(self.get_device_live_power_kw(e) for e in self.device_entries if not self.committed.get(e))
        flow = {
            "grid_kw": round(self.grid_power_kw, 3),
            "phase_a": {ph: round(self.phase_currents.get(ph, 0.0), 2) for ph in ("L1", "L2", "L3")},
            "grid_limiter": {
                "internal_a": self.limiters.internal_limit_a,
                "external_a": self.limiters.external_limit_a,
                "rated_a": rated,
                "binding": "external" if (self.limiters.external_limit_a and self.limiters.external_limit_a
                                          < self.limiters.internal_limit_a) else "internal",
            },
            "tariff_limiter": {
                "hour_allowance_kwh": self.hour_allowance_kwh,
                "energy_this_hour_kwh": round(self.energy_this_hour_kwh, 3),
                "limit_now_kw": self.limit_now_kw,
                "safe_mode": self.safe_mode_active,
            },
            "overload": oa,
            "baseload_kw": round(max(0.0, self.grid_power_kw - committed_live - uncommitted_live), 3),
            "uncommitted_kw": round(uncommitted_live, 3),
            "committed_kw": round(committed_live, 3),
            "distribution": self.distributor.last_summary,
            "edges": self.distributor.last_edges,
        }
        history_entities = {
            "grid_power": cfg.get(CONF_ACTIVE_POWER_SENSOR),
            "currents": {ph: cfg.get(k) for ph, k in (("L1", CONF_CURRENT_L1_SENSOR), ("L2", CONF_CURRENT_L2_SENSOR), ("L3", CONF_CURRENT_L3_SENSOR))},
            "voltages": {lbl: cfg.get(k) for lbl, k in (("L1-L2", CONF_VOLTAGE_L12_SENSOR), ("L2-L3", CONF_VOLTAGE_L23_SENSOR), ("L3-L1", CONF_VOLTAGE_L31_SENSOR))},
            "devices": {eid: self.own_entity_id("sensor", f"{eid}_power") for eid in self.device_entries},
        }
        # 2.22.0: the entity behind each tile on the panel – a click opens Home Assistant's history dialog
        hub_id = self.hub_entry.entry_id
        tile_entities = {key: self.own_entity_id("sensor", f"{hub_id}_{key}") for key in (
            "energy_this_hour", "monthly_max", "energy_price", "monthly_cost", "capacity_charge", "grid_tariff",
            "norgespris_remaining", "shadow_benefit", "monthly_energy", "status_text")}
        grid_st = self.hass.states.get(cfg.get(CONF_ACTIVE_POWER_SENSOR) or "")
        grid_age = None if grid_st is None or grid_st.state in ("unknown", "unavailable") \
            else round(max(0.0, (dt_util.utcnow() - self._last_seen(grid_st)).total_seconds()), 1)
        devices = []
        for eid in self.device_entries:
            a = self.device_attributes(eid)
            devices.append({k: a.get(k) for k in (
                "entry_id", "name", "device_type", "committed", "priority_now", "plan_priority", "dist_priority",
                "ui_status", "live_kw", "allocated_kw", "lent_kw", "nominal_kw", "phase_pair", "next_action", "hold_remaining_s",
                "current_temp", "comfort_temp", "eco_temp", "nominal_temp", "soc", "target_soc", "finish_by",
                "runtime_required_h", "runtime_today_h", "energy_today_kwh", "entities", "forecast_only",
                "governor", "governor_enabled", "dist_status", "dist_reason", "dist_note", "has_power_sensor", "power_source")})
            devices[-1]["plan_72h"] = self.plans_72h.get(eid)
            devices[-1]["heater_kind"] = a.get("heater_kind")
            devices[-1]["deadline_enabled"] = a.get("deadline_enabled")
            devices[-1]["min_soc"] = a.get("min_soc") if a.get("min_soc_enabled") else None
            devices[-1]["last_command"] = a.get("last_command")

        try:
            status = self.status_lines(now)              # 2.29.0: status text on the Overview
        except Exception:  # noqa: BLE001
            status = []
        return {
            "now": now.isoformat(),
            "version": VERSION,
            "status": [{"icon": x["icon"], "text": x["text"], "level": x["level"]} for x in status],
            "mode": self.mode.value,
            "occupancy": self.occupancy_state_now(),
            "occupancy_selected": self.occupancy_selected,
            "occupancy_scheduled": self.occupancy_scheduled_now(),
            "occupancy_labels": OCCUPANCY_LABELS,
            "entities": {
                "occupancy_select": self.own_entity_id("select", f"{self.hub_entry.entry_id}_occupancy_select"),
                "mode_select": self.own_entity_id("select", f"{self.hub_entry.entry_id}_mode"),
                "shadow_select": self.own_entity_id("select", f"{self.hub_entry.entry_id}_shadow_model"),
            },
            "norgespris": pe.norgespris_status(now, self.energy_this_hour_kwh),
            "flow": flow,
            "history_entities": history_entities,
            "tile_entities": tile_entities,
            "plan_history": self.plan_history[-168:],
            "price_model": PRICE_MODEL_LABELS.get(pe.price_model, str(pe.price_model)),
            "price_model_key": pe.price_model.value,
            "plan": {
                "start": start.isoformat(),
                "index_now": pidx,
                "solved": self.last_plan_ts.isoformat() if self.last_plan_ts else None,
                "solver": self.plan_result.solver,
                "solve_ms": self.plan_result.solve_ms,
                "baseload_72h": self.plan_baseload_72h,
                "price_72h": prices_72h,
                "spot_72h": spot_72h,
                "spot_forecast_72h": spot_fc_72h,
                "forecast_accuracy": pe.forecast_accuracy(),
                "energy_72h": energy_72h,
                "grid_period_72h": periods_72h,
                "hour_cap_72h": pe.hourly_cap_series_72h(start),
                "uncontrolled_72h": self.plan_result.uncontrolled_72h,
                "occupancy_72h": [OccupancyProfile.dominant_state(x) for x in self.occ_hour_states],
                "slots_per_hour": self.plan_spp,
                "price_15m": self._aligned_15m(ps.total_price_15m if ps else None, start),
                "spot_15m": [None if v is None else round(v * (1 + pe.vat_percent / 100.0), 4)
                             for v in self._aligned_15m(ps.raw_spot_15m if ps else None, start)],
            },
            "control": self.control.to_dict(),
            "urgent": self.urgent_now(),
            "settings": self._settings_entities(),
            "thermal_zones": self.thermal_zones_payload(),
            "inner_doors": [dict(x) for x in self.inner_doors],
            "eco_hold_off": sorted(self.eco_hold_off),
            "hotwater_models": self.hotwater_models_payload(),
            "appliances": self.appliances_payload(),
            "tariff_editor": self.tariff_editor_payload(),
            "schedules": self.schedules_payload(),
            "kpi": {
                "grid_power_kw": round(self.grid_power_kw, 3),
                "grid_seen_age_s": grid_age,                 # 2.22.0: seconds since the grid sensor last reported
                "limit_now_kw": self.limit_now_kw,
                "energy_this_hour_kwh": round(self.energy_this_hour_kwh, 3),
                "energy_projected_kwh": self.energy_projected_kwh,
                "hour_allowance_kwh": self.hour_allowance_kwh,
                "active_step_kw": pe.active_tariff_kw,
                "selected_step_kw": pe.selected_tariff_kw,
                "top3_mean_kw": round(pe.monthly_max_kw, 3),
                "peaks_corrected": len(pe.peak_overrides),
                "capacity_charge_nok": pe.capacity_charge_nok(),
                "price_now": price_now,
                "month_cost_nok": round(pe.monthly_cost_nok + pe.supplier_fee_month_nok(), 2),
                "supplier_fee_nok": pe.supplier_fee_month_nok(),
                "month_energy_kwh": round(pe.monthly_energy_kwh, 2),
                "shadow_benefit_nok": shadow.get("benefit_nok") if shadow else None,
                "warning": self.warning_active,
                "safe_mode": self.safe_mode_active,
                "safe_mode_sensor_ok": self.safe_mode_sensor_ok,
                "startup_wait": self.startup_wait,
                "safe_mode_latched": self._safe_mode_hour is not None,
                "safe_mode_since": self._safe_mode_since.isoformat() if self._safe_mode_since else None,
                "step_locked": pe.active_tariff_kw > pe.selected_tariff_kw,
                "pending_step_kw": pe.pending_tariff_kw,
                "hour_energy_source": self.hour_energy_source,
                "p_avg_60m_kw": self.p_avg_60m_kw,
                "month_source": self.month_source,
            },
            "notifications": self.notifications_payload(),
            "presence": self.presence_payload(),
            "booking": self.booking_payload(),
            "panel_ui": dict(self.panel_ui),
            "priority_off": list(self.priority_off),
            "step_advice": self.step_advice,
            "daily_peaks": self.daily_peaks_payload(),
            "price_lists": self.price_lists_payload(),
            "supplier_lists": self.price_lists_payload("supplier"),
            "phases": {
                ph: {"amps": round(self.phase_currents.get(ph, 0.0), 2), "rated_a": rated.get(ph),
                     **self.limiters.oa.snapshot().get(ph, {})}
                for ph in ("L1", "L2", "L3")
            },
            "residence": self.residence_type,
            "grid_system": self._hub_cfg().get(CONF_GRID_SYSTEM) or "it_3ph",
            "phases_used": self.phases_used(),
            "devices": devices,
            "occupancy_days": occ_days,
            "shadow": shadow,
            "tariff": {"name": version.name, "valid_from": version.valid_from,
                       "valid_to": version_valid_to(pe.grid_tariff, version), "today": tariff_today,
                       "capacity_steps": cap_steps},
        }

    def _build_state_snapshot(self) -> dict[str, Any]:
        return {
            "grid_power_kw": round(self.grid_power_kw, 3),
            "limit_now_kw": self.limit_now_kw,
            "hour_allowance_kwh": self.hour_allowance_kwh,
            "p_avg_60m_kw": self.p_avg_60m_kw,
            "energy_this_hour_kwh": round(self.energy_this_hour_kwh, 3),
            "energy_projected_kwh": self.energy_projected_kwh,
            "monthly_max_kw": round(self.price_engine.monthly_max_kw, 3),
            "monthly_energy_kwh": round(self.price_engine.monthly_energy_kwh, 3),
            # 2.17.2: incl. the supplier's fixed monthly fee (energy + grid energy + fee; the
            # capacity charge is its own sensor)
            "monthly_cost_nok": round(self.price_engine.monthly_cost_nok + self.price_engine.supplier_fee_month_nok(), 2),
            "supplier_fee_nok": self.price_engine.supplier_fee_month_nok(),
            "current_l1": round(self.phase_currents["L1"], 2),
            "current_l2": round(self.phase_currents["L2"], 2),
            "current_l3": round(self.phase_currents["L3"], 2),
            "capacity_charge_nok": self.price_engine.capacity_charge_nok(),
            "occupancy": self.occupancy_state_now(),
            "overload": self.limiters.oa.snapshot(),
            "warning": self.warning_active,
            "safe_mode": self.safe_mode_active,
        }


def async_track_interval(hass: HomeAssistant, action, interval: timedelta):
    """Small alias kept for readability in async_initialize."""
    return async_track_time_interval(hass, action, interval)


SCHEDULE_TYPES = (DeviceType.CLIMATE_HEATING, DeviceType.CLIMATE_HOTWATER, DeviceType.SWITCH)


def window_list(value: Any) -> list[str]:
    """Door/window sensors of a zone as a list (one entity id before 2.14.0, a list since)."""
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if v]


def get_hub_coordinator(hass: HomeAssistant) -> PowerControllerCoordinator | None:
    """Return the (single) hub coordinator, or None if the hub is not set up yet."""
    for val in hass.data.get(DOMAIN, {}).values():
        if isinstance(val, PowerControllerCoordinator):
            return val
    return None
