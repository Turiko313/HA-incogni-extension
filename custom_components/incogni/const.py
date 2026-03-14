"""Constants for the Incogni integration."""

DOMAIN = "incogni"

# Configuration keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
CONF_ACCOUNT_NAME = "account_name"

# API
API_BASE_URL = "https://incogni.com"
GRAPHQL_BASE_URL = "https://data.incogni.com/graphql"
API_LOGIN_PATH = "/auth/api/login"
API_STATS_PATH = "/api/removal-requests/stats"
API_BROKERS_PATH = "/api/removal-requests"
API_STATS_PATH_CANDIDATES = (
    API_STATS_PATH,
    "/auth/api/removal-requests/stats",
)
API_BROKERS_PATH_CANDIDATES = (
    API_BROKERS_PATH,
    "/auth/api/removal-requests",
)

# Data update interval in minutes
DEFAULT_SCAN_INTERVAL = 30

# Broker criticality levels
BROKER_SEVERITY_HIGH = "high"
BROKER_SEVERITY_MEDIUM = "medium"
BROKER_SEVERITY_LOW = "low"

# Request statuses
STATUS_COMPLETED = "completed"
STATUS_IN_PROGRESS = "in_progress"
STATUS_SENT = "sent"
STATUS_SCHEDULED = "scheduled"

# Sensor types
SENSOR_COMPLETED = "completed"
SENSOR_IN_PROGRESS = "in_progress"
SENSOR_TOTAL_SENT = "total_sent"
SENSOR_SCHEDULED = "scheduled"
SENSOR_BROKERS_HIGH = "brokers_high_risk"
SENSOR_BROKERS_MEDIUM = "brokers_medium_risk"
SENSOR_BROKERS_LOW = "brokers_low_risk"
SENSOR_BROKERS_TOTAL = "brokers_total"

# Token refresh margin in seconds
TOKEN_REFRESH_MARGIN = 300

# Device info constants
DEVICE_MANUFACTURER = "Surfshark"
DEVICE_MODEL = "Incogni"
