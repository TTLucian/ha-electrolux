"""The Electrolux constants."""

from enum import StrEnum
from typing import Literal

from homeassistant.const import EntityCategory, Platform
from homeassistant.const import __version__ as HA_VERSION

# Base component constants
NAME = "Electrolux Custom"
DOMAIN = "electrolux_custom"
USER_AGENT = f"HomeAssistant/{HA_VERSION} ElectroluxCustom"
NEW_APPLIANCE_SIGNAL = f"{DOMAIN}_new_appliance"

# Platforms
BINARY_SENSOR = Platform.BINARY_SENSOR
BUTTON = Platform.BUTTON
CLIMATE = Platform.CLIMATE
FAN = Platform.FAN
IMAGE = Platform.IMAGE
HUMIDIFIER = Platform.HUMIDIFIER
LIGHT = Platform.LIGHT
NUMBER = Platform.NUMBER
SELECT = Platform.SELECT
SENSOR = Platform.SENSOR
SWITCH = Platform.SWITCH
TEXT = Platform.TEXT
VACUUM = Platform.VACUUM
PLATFORMS = [
    BINARY_SENSOR,
    BUTTON,
    CLIMATE,
    FAN,
    HUMIDIFIER,
    IMAGE,
    LIGHT,
    NUMBER,
    SELECT,
    SENSOR,
    SWITCH,
    TEXT,
    VACUUM,
]


class ApplianceDesyncAttribute(StrEnum):
    """Operational state attributes evaluated for SSE stream desynchronization.

    Each attribute corresponds to an active state-bearing property across the
    14 appliance catalogs that must be pushed in real-time over the SSE stream.
    Passive sensor decay (e.g. displayTemperatureC cooldown) and internal counters
    (e.g. filterLife) are intentionally omitted to prevent false reconnects on idle devices.
    """

    # Operational lifecycle across Laundry, Dishwashers, Ovens, Hobs
    APPLIANCE_STATE = "applianceState"

    # Physical access & safety across Laundry, Dishwashers, Refrigerators, Ovens
    DOOR_STATE = "doorState"
    DOOR_LOCK = "doorLock"

    # Cycle countdown timer
    TIME_TO_END = "timeToEnd"

    # Power status across Climate, Air Purifiers, Dehumidifiers, Refrigerators
    POWER_STATE = "powerState"

    # Operating modes across Climate, Air Purifiers, Hobs
    WORK_MODE = "workMode"
    HOB_WORK_MODE = "hobWorkMode"

    # Robotic Vacuum Cleaners (RVC) active states
    STATUS = "status"
    ROBOT_STATUS = "robotStatus"
    ACTIVITY = "activity"

    # Temperature setpoints across Climate, Ovens, Refrigerators
    TARGET_TEMPERATURE_C = "targetTemperatureC"
    TARGET_TEMPERATURE_F = "targetTemperatureF"

    # Fan speeds across Climate, Air Purifiers, Hoods
    FAN_SPEED = "fanSpeed"

    # Program selection
    PROGRAM = "program"
    PROGRAM_UID = "programUID"

    # Washer spin speed. Reported as userSelections/analogSpinSpeed, and matched
    # on the leaf name. Guarded because a stale poll otherwise reverts the value
    # the user just picked, and because the next command is built from that
    # state - so a wrong spin speed silently propagates into the next write.
    ANALOG_SPIN_SPEED = "analogSpinSpeed"

    # Connectivity state. Reported as connectivityState. Guarded because a stale
    # REST poll can put back a "disconnected" that SSE has already replaced,
    # blanking every entity on the appliance for minutes (#266).
    CONNECTIVITY_STATE = "connectivityState"

    # Cavity illumination & physical alerts
    CAVITY_LIGHT = "cavityLight"
    WATER_TANK_EMPTY = "waterTankEmpty"
    FOOD_PROBE_INSERTION_STATE = "foodProbeInsertionState"


# Configuration and options
CONF_API_KEY = "api_key"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_TOKEN_EXPIRES_AT = "token_expires_at"

# Token validity
ACCESS_TOKEN_VALIDITY_SECONDS = 43200  # 12 hours

# Defaults
DEFAULT_WEBSOCKET_RENEWAL_DELAY = 7200  # 2 hours - balance between connection stability and rate limiting

# these are attributes that appear in the state file but not in the capabilities.
# defining them here and in the catalog will allow these devices to be added dynamically
# NOTE: networkInterface/linkQualityIndicator is now discovered via API capabilities (no longer needs to be here)
STATIC_ATTRIBUTES = [
    "connectivityState",  # Appliance connectivity status
    "applianceMode",
    "applianceState",  # Appliance operational state
]

# Icon mappings for default executeCommands
icon_mapping = {
    "OFF": "mdi:power-off",
    "ON": "mdi:power-on",
    "START": "mdi:play",
    "STOPRESET": "mdi:stop",
    "PAUSE": "mdi:pause",
    "RESUME": "mdi:play-pause",
}

# List of attributes to ignore and that won't be added as entities (regex format)
# NOTE: networkInterface parent is NOT blocked here - safe children (linkQualityIndicator, swVersion, otaState)
# are allowed through catalog, while dangerous ones (command, startUpCommand) are blocked by DANGEROUS_ENTITIES_BLACKLIST
ATTRIBUTES_BLACKLIST: list[str] = [
    "^fCMiscellaneous.+",  # Block fCMiscellaneous from API; whitelist allows specific children (waterUsage, tankAReserve, tankBReserve)
    "fcOptisenseLoadWeight.*",  # Catalog-only with special error code filtering in sensor.py
    "applianceMainBoardSwVersion",  # Catalog-only diagnostic info (disabled by default)
    "coolingValveState",  # Catalog-only exposure for refrigerators
    "^applianceCareAndMaintenance",  # Internal maintenance counters/thresholds - cryptic names, no user value
    "^fCPN_TD(Alert|EndOfCycle|Maintenances)$",  # Internal tumble-dryer push-notification flags, no live user value
    "^dCPN_DW(Alert|EndOfCycle|Maintenances)$",  # Internal dishwasher push-notification flags, no live user value
    "^fCApplianceFeature_EUDryWhatWashed$",  # Internal appliance feature flag, no user-facing state/control
    "^hMEPN_DHAlerts$",  # Internal dehumidifier notification flag, no live user-facing value
    "^fPRPN_",  # Internal refrigerator push-notification flags (AirFilter/WaterFilter Change/Order), no user value (#194)
    "^fSPN_",  # Internal refrigerator status-notification flags (e.g. CRConnectionLost), no user value (#194)
    "^dummy_for_empty_cycle(_DW)?$",  # Placeholder/internal sentinel capability used for empty-cycle programs
    "^hideExecuteCommand$",  # Internal API trigger-control flag (governs executeCommand visibility via triggers)
    "^keyModel$",  # Hardware identity constant, no user-facing value
]

ATTRIBUTES_WHITELIST: list[str] = [".*waterUsage", ".*tankAReserve", ".*tankBReserve"]

# Dangerous entities that should NEVER be created (even if in catalog or API)
# These control low-level system functions that can permanently damage appliance functionality
# Pattern matching is case-sensitive and uses regex format
# Patterns match the entity attribute path (e.g., "networkInterface/command")
# Note: Removing $ anchor to catch any potential child paths or variations
DANGEROUS_ENTITIES_BLACKLIST: list[str] = [
    r"^networkInterface/startUpCommand",  # Contains UNINSTALL - can factory reset network module
    r"^networkInterface/command",  # Contains APPLIANCE_AUTHORIZE, USER_*AUTHORIZE - can unpair appliance
]

# Rules to simplify the naming of entities
RENAME_RULES: list[str] = [
    r"^userSelections\/[^_]+_",
    r"^userSelections\/",
    r"^fCMiscellaneousState\/[^_]+_",
    r"^fCMiscellaneousState\/",
]

# List of entity names that need to be updated to 0 manually when they are close to 0
TIME_ENTITIES_TO_UPDATE = ["timeToEnd"]

# Auto-dosing constants
AUTODOSE_OFF = "AUTODOSE_OFF"
AUTODOSE_DETERGENT_DUAL_OFF = "AUTODOSE_DETERGENT_DUAL_OFF"
AUTODOSE_DETERGENT_DUAL_ON = "AUTODOSE_DETERGENT_DUAL_ON"
AUTODOSE_LINK_OFF = "AUTODOSE_LINK_OFF"
AUTODOSE_LINK_ON = "AUTODOSE_LINK_ON"
AUTODOSE_SOFTENER_OFF = "AUTODOSE_SOFTENER_OFF"
AUTODOSE_SOFTENER_ON = "AUTODOSE_SOFTENER_ON"

# Common capability patterns
CAPABILITY_READ_STRING = {"access": "read", "type": "string"}
CAPABILITY_READWRITE_STRING = {"access": "readwrite", "type": "string"}
CAPABILITY_READ_NUMBER = {"access": "read", "type": "number"}
CAPABILITY_READWRITE_NUMBER = {"access": "readwrite", "type": "number"}
CAPABILITY_READ_BOOLEAN = {"access": "read", "type": "boolean"}
CAPABILITY_READWRITE_BOOLEAN = {"access": "readwrite", "type": "boolean"}
CAPABILITY_READ_TEMPERATURE = {"access": "read", "type": "temperature"}
CAPABILITY_READWRITE_TEMPERATURE = {"access": "readwrite", "type": "temperature"}
CAPABILITY_READ_ALERT = {"access": "read", "type": "alert"}

# Entity category constants
ENTITY_CATEGORY_DIAGNOSTIC = EntityCategory.DIAGNOSTIC
ENTITY_CATEGORY_CONFIG = EntityCategory.CONFIG

# Icon constants
ICON_ALERT = "mdi:alert"
ICON_ALERT_CIRCLE = "mdi:alert-circle"
ICON_STATE_MACHINE = "mdi:state-machine"
ICON_INFORMATION = "mdi:information-outline"
ICON_FLASK = "mdi:flask"
ICON_UPDATE = "mdi:update"
ICON_WIFI = "mdi:wifi"
ICON_LOCK = "mdi:lock"
ICON_NUMERIC = "mdi:numeric"
ICON_LIGHTBULB = "mdi:lightbulb"
ICON_SNOWFLAKE_THERMOMETER = "mdi:snowflake-thermometer"
ICON_THERMOMETER = "mdi:thermometer"
ICON_PLAY_PAUSE = "mdi:play-pause"
ICON_FRIDGE_VARIANT = "mdi:fridge-variant"
ICON_THERMOMETER_PROBE = "mdi:thermometer-probe"
ICON_CHEF_HAT = "mdi:chef-hat"
ICON_REMOTE = "mdi:remote"
ICON_TIMELAPSE = "mdi:timelapse"

# Temperature fallback constants (when API doesn't provide values)
# Oven temperature fallbacks
TEMP_OVEN_MAX_C = 230.0  # Typical oven maximum temperature in Celsius
TEMP_OVEN_MAX_F = 446.0  # Typical oven maximum temperature in Fahrenheit (~230°C)
TEMP_OVEN_MIN_C = 35.0  # Typical oven minimum temperature in Celsius
TEMP_OVEN_STEP = 5.0  # Typical oven temperature step increment

# Food probe temperature fallbacks
TEMP_PROBE_MAX_C = 99.0  # Typical food probe maximum in Celsius
TEMP_PROBE_MAX_F = 210.0  # Typical food probe maximum in Fahrenheit (~99°C)

# Writable cooking-temperature controls exposed in companion unit pairs. The
# API may advertise only one side while still reporting both values.
TEMPERATURE_UNIT_PAIRS: dict[str, str] = {
    "targetTemperatureC": "targetTemperatureF",
    "targetTemperatureF": "targetTemperatureC",
    "targetFoodProbeTemperatureC": "targetFoodProbeTemperatureF",
    "targetFoodProbeTemperatureF": "targetFoodProbeTemperatureC",
}

TEMPERATURE_UNIT_PAIR_APPLIANCE_TYPES: frozenset[str] = frozenset(
    {
        "ov",
        "so",
    }
)

LEGACY_AC_TEMPERATURE_APPLIANCE_TYPES: frozenset[str] = frozenset(
    {
        "ac",
        "ca",
        "azul",
        "bogong",
        "panther",
        "telica",
    }
)

# Default number entity fallbacks (for non-temperature entities)
DEFAULT_NUMBER_MAX = 100.0
DEFAULT_NUMBER_MIN = 0.0
DEFAULT_NUMBER_STEP = 1.0

# Number entity UI mode selection threshold
# Controls when to use SLIDER (≤threshold steps) vs BOX (>threshold steps)
# SLIDER: Better for small ranges with visual feedback (e.g., temperature 30-230°C in 5° steps = 41 steps)
# BOX: Better for large ranges where typing is faster (e.g., time 0-1440 min in 1 min steps = 1440 steps)
NUMBER_MODE_SLIDER_MAX_STEPS = 100

# Time conversion constants
TIME_INVALID_SENTINEL = -1  # Indicates invalid/unset time value
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
SECONDS_PER_DAY = 86400

# Appliance state constants
# Food probe states
FOOD_PROBE_STATE_INSERTED = "INSERTED"
FOOD_PROBE_STATE_NOT_INSERTED = "NOT_INSERTED"

# Remote control states
# Different appliances report different remote control states:
# - ENABLED: Standard remote control enabled
# - NOT_SAFETY_RELEVANT_ENABLED: Remote control enabled for non-safety features
# - persistentRemoteControl: Always-on remote control
# - DISABLED: Remote control disabled by user or safety lock
REMOTE_CONTROL_ENABLED = "ENABLED"
REMOTE_CONTROL_NOT_SAFETY_RELEVANT_ENABLED = "NOT_SAFETY_RELEVANT_ENABLED"
REMOTE_CONTROL_DISABLED = "DISABLED"

# Time value sentinels
TIME_INVALID_OR_NOT_SET = "INVALID_OR_NOT_SET_TIME"

# Connectivity states
CONNECTIVITY_STATE_CONNECTED = "connected"
CONNECTIVITY_STATE_DISCONNECTED = "disconnected"

# Type definitions
AlertType = Literal[
    "CHECK_DOOR",
    "CHECK_DRAIN_FILTER",
    "CHECK_INLET_TAP",
    "CLEAN_FLUFF_DRAWER",
    "DETERGENT_OVERDOSING",
    "DOOR",
    "EMPTY_WATER_CONTAINER",
    "MACHINE_RESTART",
    "POWER_FAILURE",
    "STEAM_TANK_FULL",
    "TOP_UP_SALT",
    "UNBALANCED_LAUNDRY",
    "UNSTABLE_SUPPLY_VOLTAGE",
    "WATER_CONTAINER",
    "WATER_LEAK",
    "BUS_HIGH_VOLTAGE",
    "COMMUNICATION_FAULT",
    "DRAIN_PAN_FULL",
    "INDOOR_DEFROST_THERMISTOR_FAULT",
]

CapabilityType = Literal["string", "number", "boolean", "alert", "temperature"]
AccessType = Literal["read", "readwrite", "write", "constant"]
ApplianceType = Literal[
    "OV",
    "CR",
    "WM",
    "WD",
    "AC",
    "CA",
    "DW",
    "Azul",
    "Panther",
    "Bogong",
    "Telica",
    "Cybele",
    "Gordias",
    "PUREi9",
    "700series",
]
